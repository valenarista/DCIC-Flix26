import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.config import Settings
from app.routers import health
from dcicflix_shared.logging import setup_logging
from dcicflix_shared.mongo import connect_mongo

settings = Settings()
setup_logging(settings.service_name, settings.log_level)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    mongo = await connect_mongo(settings.mongo_uri)
    app.state.db = mongo[settings.mongo_db]
    logger.info("assistant started")
    try:
        yield
    finally:
        await mongo.close()


app = FastAPI(title="DCIC-Flix26 assistant", lifespan=lifespan)
app.include_router(health.router)
