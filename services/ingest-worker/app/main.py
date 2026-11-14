import asyncio
import logging
import signal

from app.config import Settings
from dcicflix_shared.logging import setup_logging
from dcicflix_shared.messaging import connect_broker, declare_topology, open_channel
from dcicflix_shared.mongo import connect_mongo

settings = Settings()
setup_logging(settings.service_name, settings.log_level)
logger = logging.getLogger(__name__)


async def main() -> None:
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)

    mongo = await connect_mongo(settings.mongo_uri)
    broker = await connect_broker(settings.rabbitmq_url)
    channel = await open_channel(broker)
    await declare_topology(channel)
    logger.info("ingest-worker started")
    try:
        await stop.wait()
    finally:
        await broker.close()
        await mongo.close()


if __name__ == "__main__":
    asyncio.run(main())
