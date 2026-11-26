from motor.motor_asyncio import AsyncIOMotorClient, AsyncIOMotorDatabase

from .config import settings

client = AsyncIOMotorClient(settings.mongodb_url)
database: AsyncIOMotorDatabase = client[settings.database_name]


async def close_database() -> None:
    client.close()
