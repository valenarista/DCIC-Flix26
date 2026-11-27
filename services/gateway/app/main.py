import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI

from app.cache import TtlCache
from app.config import Settings
from app.errors import register_error_handlers
from app.routers import (
    assistant,
    audit,
    catalog,
    health,
    interactions,
    recommendations,
    status,
    translate,
)
from app.status_hub import StatusHub
from dcicflix_shared.logging import setup_logging
from dcicflix_shared.messaging import connect_broker, declare_topology, open_channel
from dcicflix_shared.middleware import RequestIdMiddleware
from dcicflix_shared.mongo import connect_mongo

# El recomendador responde desde memoria: si tarda más, para el estado es como si no estuviera.
RECOMMENDER_PROBE_TIMEOUT = httpx.Timeout(1.0, connect=0.5)
# nginx corta a los 60 s de espera por el upstream: cortar antes permite responder un
# error con formato en lugar del 504 en HTML de nginx.
ASSISTANT_TIMEOUT = httpx.Timeout(55.0, connect=0.5)

settings = Settings()
setup_logging(settings.service_name, settings.log_level)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    mongo = await connect_mongo(settings.mongo_uri)
    broker = await connect_broker(settings.rabbitmq_url)
    channel = await open_channel(broker)
    await declare_topology(channel)
    app.state.db = mongo[settings.mongo_db]
    app.state.raw_db = mongo[settings.raw_mongo_db]
    app.state.broker = broker
    app.state.channel = channel
    app.state.cache = TtlCache()
    async with (
        httpx.AsyncClient(
            base_url=settings.recommender_url, timeout=RECOMMENDER_PROBE_TIMEOUT
        ) as recommender,
        httpx.AsyncClient(
            base_url=settings.assistant_url, timeout=ASSISTANT_TIMEOUT
        ) as assistant_client,
    ):
        app.state.assistant_client = assistant_client
        hub = StatusHub(app.state.db, recommender)
        await hub.start(await open_channel(broker))
        app.state.status_hub = hub
        logger.info("gateway started")
        try:
            yield
        finally:
            await hub.stop()
            await broker.close()
            await mongo.close()


app = FastAPI(
    title="DCIC-Flix26 API",
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
    redoc_url=None,
    lifespan=lifespan,
)
app.add_middleware(RequestIdMiddleware)
register_error_handlers(app)
app.include_router(health.router)
for router in (
    status.router,
    catalog.router,
    interactions.router,
    recommendations.router,
    audit.router,
    translate.router,
    assistant.router,
):
    app.include_router(router)
