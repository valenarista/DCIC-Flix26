import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI

from app.chat import router as chat
from app.chat.pipeline import ChatService
from app.config import Settings
from app.errors import register_error_handlers
from app.routers import health
from app.translate import router as translate
from app.translate.translator import Translator
from dcicflix_shared.llm import LlmClient
from dcicflix_shared.logging import setup_logging
from dcicflix_shared.middleware import RequestIdMiddleware
from dcicflix_shared.mongo import connect_mongo

# El recomendador responde desde memoria: si tarda más, el chat degrada a Mongo.
RECOMMENDER_TIMEOUT = httpx.Timeout(2.0, connect=0.5)

settings = Settings()
setup_logging(settings.service_name, settings.log_level)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    mongo = await connect_mongo(settings.mongo_uri)
    app.state.db = mongo[settings.mongo_db]
    llm = LlmClient.from_settings(settings, app.state.db, settings.llm_concurrency)
    recommender = httpx.AsyncClient(base_url=settings.recommender_url, timeout=RECOMMENDER_TIMEOUT)
    app.state.translator = Translator(llm)
    app.state.chat = ChatService(llm, app.state.db, recommender)
    logger.info("assistant started")
    try:
        yield
    finally:
        await recommender.aclose()
        await llm.aclose()
        await mongo.close()


app = FastAPI(title="DCIC-Flix26 assistant", lifespan=lifespan)
app.add_middleware(RequestIdMiddleware)
register_error_handlers(app)
app.include_router(health.router)
app.include_router(translate.router)
app.include_router(chat.router)
