"""Configurable language model access. All calls return JSON matching a schema and are metered."""
import asyncio
import base64
import json
import logging
import re
import time
from dataclasses import dataclass, field
from decimal import Decimal

import httpx

from app.db import SessionLocal
from app.models import UsageRecord
from app.services.settings import get_integration

log = logging.getLogger(__name__)
ANTHROPIC_VERSION = "2026-10-21"
RETRYABLE = {408, 409, 429, 500, 502, 503, 504, 529}


class LLMError(Exception):
    pass


@dataclass
class Task:
    purpose: str  # understand | reply | summary | image
    system: str
    prompt: str
    schema: dict
    context: dict = field(default_factory=dict)  # structured facts; only the offline mock reads this
    images: list[tuple[str, bytes]] = field(default_factory=list)
    conversation_id: int | None = None


def object_schema(**properties) -> dict:
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


def nullable(kind: str = "string", description: str = "") -> dict:
    return {"type": [kind, "null"], **({"description": description} if description else {})}


def http_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=httpx.Timeout(60, connect=10))


async def run(task: Task) -> dict:
    async with SessionLocal() as session:
        config = await get_integration(session, "llm")
    tier = "understanding" if task.purpose == "understand" else "reply"
    model, started = config[f"{tier}_model"], time.monotonic()
    usage = (0, 0)
    try:
        if config["provider"] == "mock":
            from app.services import mock_llm
            model, result = "rule-based", mock_llm.run(task)
        elif config["provider"] == "anthropic":
            result, usage = await _anthropic(config, model, task)
        else:
            result, usage = await _openai(config, model, task)
    except LLMError:
        await _record(config, tier, model, task, usage, started, success=False)
        raise
    await _record(config, tier, model, task, usage, started, success=True)
    return result


async def _record(config, tier, model, task, usage, started, success) -> None:
    cost = Decimal(0)
    if config["provider"] != "mock":
        cost = (Decimal(str(config[f"{tier}_input_price"])) * usage[0]
                + Decimal(str(config[f"{tier}_output_price"])) * usage[1]) / 1_000_000
    async with SessionLocal() as session:
        session.add(UsageRecord(provider=config["provider"], model=model, purpose=task.purpose, input_tokens=usage[0],
                                output_tokens=usage[1], cost_usd=cost, success=success,
                                latency_ms=int((time.monotonic() - started) * 1000),
                                conversation_id=task.conversation_id))
        await session.commit()


async def _post(url: str, headers: dict, body: dict) -> dict:
    error = "no response"
    async with http_client() as client:
        for attempt in range(3):
            if attempt:
                await asyncio.sleep(0.5 * 3 ** (attempt - 1))
            try:
                response = await client.post(url, headers=headers, json=body)
            except httpx.HTTPError as failure:
                error = type(failure).__name__
                continue
            if response.is_success:
                return response.json()
            error = f"HTTP {response.status_code}: {response.text[:300]}"
            if response.status_code not in RETRYABLE:
                break
    log.warning("LLM request failed: %s", error)
    raise LLMError(error)


async def _anthropic(config: dict, model: str, task: Task) -> tuple[dict, tuple[int, int]]:
    content: list[dict] = [
        {"type": "image", "source": {"type": "base64", "media_type": mime, "data": base64.b64encode(data).decode()}}
        for mime, data in task.images]
    content.append({"type": "text", "text": task.prompt})
    data = await _post(
        (config["base_url"].rstrip("/") or "https://api.anthropic.com") + "/v1/messages",
        {"x-api-key": config["api_key"], "anthropic-version": ANTHROPIC_VERSION},
        {"model": model, "max_tokens": 4096, "system": task.system, "messages": [{"role": "user", "content": content}],
         "output_config": {"effort": "low", "format": {"type": "json_schema", "schema": task.schema}}})
    tokens = data.get("usage", {})
    usage = (tokens.get("input_tokens", 0), tokens.get("output_tokens", 0))
    if data.get("stop_reason") in ("refusal", "max_tokens"):
        raise LLMError(f"Model stopped: {data['stop_reason']}")
    return parse_json("".join(b.get("text", "") for b in data["content"] if b["type"] == "text"), task.schema), usage


async def _openai(config: dict, model: str, task: Task) -> tuple[dict, tuple[int, int]]:
    """OpenAI, and any server with the same chat API (Ollama, vLLM, Groq, OpenRouter...)."""
    official = config["provider"] == "openai"
    base = config["base_url"].rstrip("/") or "https://api.openai.com/v1"
    content: list[dict] = [{"type": "text", "text": task.prompt}] + [
        {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{base64.b64encode(data).decode()}"}}
        for mime, data in task.images]
    # The schema is repeated in the prompt because some compatible servers ignore response_format.
    system = f"{task.system}\n\nReply only with JSON matching this schema:\n{json.dumps(task.schema)}"
    body = {"model": model, "max_completion_tokens" if official else "max_tokens": 4096,
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": content if task.images else task.prompt}],
            "response_format": {"type": "json_schema",
                                "json_schema": {"name": task.purpose, "strict": True, "schema": task.schema}}}
    headers = {"Authorization": f"Bearer {config['api_key']}"} if config["api_key"] else {}
    data = await _post(base + "/chat/completions", headers, body)
    tokens = data.get("usage") or {}
    usage = (tokens.get("prompt_tokens", 0), tokens.get("completion_tokens", 0))
    return parse_json(data["choices"][0]["message"].get("content") or "", task.schema), usage


def parse_json(raw: str, schema: dict) -> dict:
    found = re.search(r"\{.*\}", raw, re.S)
    try:
        data = json.loads(found[0]) if found else None
    except json.JSONDecodeError:
        data = None
    if not isinstance(data, dict):
        raise LLMError("Model did not return JSON")
    missing = [name for name in schema["required"] if name not in data
               and "null" not in (schema["properties"][name].get("type") or [])]
    if missing:
        raise LLMError(f"Model reply is missing {', '.join(missing)}")
    return {name: data.get(name) for name in schema["properties"]}
