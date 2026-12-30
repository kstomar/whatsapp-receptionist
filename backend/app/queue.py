"""Redis: background jobs, conversation locks, counters and cached conversation state."""
import asyncio
import contextlib
import json
from uuid import uuid4

from arq import create_pool
from arq.connections import ArqRedis, RedisSettings

from app.config import get_config

_pool: ArqRedis | None = None
STATE_TTL = 24 * 3600


def redis_settings() -> RedisSettings:
    return RedisSettings.from_dsn(get_config().redis_url)


async def get_redis() -> ArqRedis:
    global _pool
    if _pool is None:
        _pool = await create_pool(redis_settings())
    return _pool


async def close_redis() -> None:
    global _pool
    if _pool is not None:
        await _pool.aclose()
        _pool = None


async def enqueue(job: str, *args, defer_seconds: float = 0) -> None:
    redis = await get_redis()
    await redis.enqueue_job(job, *args, _defer_by=defer_seconds or None)


async def ask(job: str, *args, timeout_seconds: float = 20):
    """Run a job in the worker and wait for its answer. Raises TimeoutError if the worker is not running."""
    redis = await get_redis()
    queued = await redis.enqueue_job(job, *args, _expires=timeout_seconds)
    return await queued.result(timeout=timeout_seconds, poll_delay=0.1)


class LockBusy(Exception):
    pass


_RELEASE = "if redis.call('get',KEYS[1])==ARGV[1] then return redis.call('del',KEYS[1]) else return 0 end"
_RENEW = "if redis.call('get',KEYS[1])==ARGV[1] then return redis.call('pexpire',KEYS[1],ARGV[2]) else return 0 end"


@contextlib.asynccontextmanager
async def lock(name: str, ttl_seconds: int = 30):
    """Exclusive lock, renewed while held. Raises LockBusy instead of waiting."""
    redis = await get_redis()
    key, token = f"lock:{name}", uuid4().hex
    if not await redis.set(key, token, nx=True, px=ttl_seconds * 1000):
        raise LockBusy(name)

    async def renew() -> None:
        while True:
            await asyncio.sleep(ttl_seconds / 3)
            await redis.eval(_RENEW, 1, key, token, ttl_seconds * 1000)

    renewer = asyncio.create_task(renew())
    try:
        yield
    finally:
        renewer.cancel()
        await redis.eval(_RELEASE, 1, key, token)


async def cache_state(conversation_id: int, version: int, state: dict) -> None:
    redis = await get_redis()
    await redis.set(f"state:{conversation_id}", json.dumps({"version": version, "state": state}), ex=STATE_TTL)


async def load_state(conversation) -> dict:
    """Redis copy if it matches the committed version, otherwise the PostgreSQL copy."""
    redis = await get_redis()
    raw = await redis.get(f"state:{conversation.id}")
    if raw:
        cached = json.loads(raw)
        if cached["version"] == conversation.state_version:
            return cached["state"]
    return dict(conversation.state or {})


async def hit_limit(name: str, limit: int, window_seconds: int) -> bool:
    redis = await get_redis()
    key = f"limit:{name}"
    async with redis.pipeline(transaction=True) as pipe:
        pipe.incr(key)
        pipe.expire(key, window_seconds, nx=True)
        count, _ = await pipe.execute()
    return count > limit
