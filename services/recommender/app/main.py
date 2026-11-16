import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.config import Settings
from app.errors import register_error_handlers
from app.middleware import request_id_middleware
from app.routers import health, recommendations
from dcicflix_shared.logging import setup_logging
from dcicflix_shared.messaging import connect_broker, declare_topology, open_channel
from dcicflix_shared.mongo import connect_mongo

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
    app.state.broker = broker
    app.state.model = None
    logger.info("recommender started")
    try:
        yield
    finally:
        await broker.close()
        await mongo.close()


app = FastAPI(title="DCIC-Flix26 recommender", lifespan=lifespan)
app.state.model = None
app.middleware("http")(request_id_middleware)
register_error_handlers(app)
app.include_router(health.router)
app.include_router(recommendations.router)
