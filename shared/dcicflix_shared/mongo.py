from pymongo import AsyncMongoClient
from pymongo.errors import ConnectionFailure

from dcicflix_shared.retry import retry_with_backoff


async def connect_mongo(uri: str) -> AsyncMongoClient:
    """Conecta esperando a que Mongo acepte conexiones. Una vez conectado, el driver
    reconecta solo si Mongo se reinicia; las operaciones en curso fallan y se reintentan."""
    client = AsyncMongoClient(uri, serverSelectionTimeoutMS=2000, tz_aware=True)

    async def ping() -> None:
        await client.admin.command("ping")

    try:
        await retry_with_backoff(ping, description="MongoDB", retry_on=(ConnectionFailure,))
    except ConnectionFailure:
        await client.close()
        raise
    return client
