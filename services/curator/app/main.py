import asyncio
import logging
import time
from datetime import UTC, datetime

from pymongo.asynchronous.database import AsyncDatabase

from app.config import Settings
from app.diagnosis import Diagnosis
from dcicflix_shared.logging import setup_logging
from dcicflix_shared.messaging import connect_broker, declare_topology, open_channel
from dcicflix_shared.mongo import connect_mongo
from dcicflix_shared.state import read_state

settings = Settings()
setup_logging(settings.service_name, settings.log_level)
logger = logging.getLogger(__name__)

REVIEW_FIELDS = {"movie_id": 1, "user_id": 1, "rating": 1, "comment": 1, "date": 1}


async def run_diagnosis(raw: AsyncDatabase) -> Diagnosis:
    started = time.monotonic()
    diagnosis = Diagnosis(await raw.movies.find().to_list(), now=datetime.now(UTC))
    async for review in raw.reviews.find({}, REVIEW_FIELDS):
        diagnosis.add_review(review)
    for rule, count in diagnosis.counts.items():
        logger.info("diagnosis %s: %d", rule, count)
    logger.info(
        "diagnosis finished in %.1fs over %d movies and %d reviews",
        time.monotonic() - started,
        diagnosis.movies,
        diagnosis.reviews,
    )
    return diagnosis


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
        if state.curation.status != "done":
            await run_diagnosis(mongo[settings.raw_db])
    finally:
        await broker.close()
        await mongo.close()


if __name__ == "__main__":
    asyncio.run(main())
