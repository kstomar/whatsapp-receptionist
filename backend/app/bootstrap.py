import asyncio

from app.config import get_config
from app.db import SessionLocal, engine
from app.services.settings import bootstrap


async def main() -> None:
    get_config().validate_secrets()
    async with SessionLocal() as session:
        await bootstrap(session)
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
