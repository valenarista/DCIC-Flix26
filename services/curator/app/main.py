import asyncio
import logging

from app.config import Settings
from dcicflix_shared.logging import setup_logging
from dcicflix_shared.messaging import connect_broker, declare_topology, open_channel
from dcicflix_shared.mongo import connect_mongo
from dcicflix_shared.state import read_state

settings = Settings()
setup_logging(settings.service_name, settings.log_level)
logger = logging.getLogger(__name__)


async def main() -> None:
    mongo = await connect_mongo(settings.mongo_uri)
    broker = await connect_broker(settings.rabbitmq_url)
    try:
        await declare_topology(await open_channel(broker))
        state = await read_state(mongo[settings.mongo_db])
        logger.info(
            "curation status=%s, active catalog=%s",
            state.curation.status,
            state.catalog.active,
        )
    finally:
        await broker.close()
        await mongo.close()


if __name__ == "__main__":
    asyncio.run(main())
