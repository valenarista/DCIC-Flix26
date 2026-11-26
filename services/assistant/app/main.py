import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.config import Settings
from app.routers import health
from app.translate import router as translate
from app.translate.translator import Translator
from dcicflix_shared.llm import LlmClient
from dcicflix_shared.logging import setup_logging
from dcicflix_shared.middleware import RequestIdMiddleware
from dcicflix_shared.mongo import connect_mongo

settings = Settings()
setup_logging(settings.service_name, settings.log_level)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    mongo = await connect_mongo(settings.mongo_uri)
    app.state.db = mongo[settings.mongo_db]
    llm = LlmClient.from_settings(settings, app.state.db, settings.llm_concurrency)
    app.state.translator = Translator(llm)
    logger.info("assistant started")
    try:
        yield
    finally:
        await llm.aclose()
        await mongo.close()


app = FastAPI(title="DCIC-Flix26 assistant", lifespan=lifespan)
app.add_middleware(RequestIdMiddleware)
app.include_router(health.router)
app.include_router(translate.router)
