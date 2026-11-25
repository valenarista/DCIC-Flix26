import asyncio
import logging
from datetime import UTC, datetime

from app.calibration import calibrate_run
from app.config import Settings
from app.curation import announce, curate
from app.imputation import Imputer
from app.pipeline import RULES_VERSION
from dcicflix_shared.llm import LlmClient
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
    db = mongo[settings.mongo_db]
    llm = LlmClient.from_settings(settings, db)
    try:
        channel = await open_channel(broker)
        await declare_topology(channel)
        state = await read_state(db)
        if state.curation.status == "done" and state.curation.rules_version == RULES_VERSION:
            logger.info("catalog already curated by run %s", state.catalog.version)
            run_id = state.catalog.version
        else:
            imputer = Imputer(llm, settings.l01_concurrency, settings.l01_text_limit)
            run_id, catalog = await curate(db, mongo[settings.raw_db], datetime.now(UTC), imputer)
            await announce(channel, settings.service_name, run_id, catalog)
        if run_id is not None:
            await calibrate_run(
                db,
                llm,
                run_id,
                per_star=settings.calibration_per_star,
                concurrency=settings.l01_concurrency,
            )
    finally:
        await llm.aclose()
        await broker.close()
        await mongo.close()


if __name__ == "__main__":
    asyncio.run(main())
