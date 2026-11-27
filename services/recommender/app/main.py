import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI

from app.config import Settings
from app.errors import register_error_handlers
from app.lifecycle import LifecycleCoordinator
from app.routers import health, recommendations
from dcicflix_shared.logging import setup_logging
from dcicflix_shared.messaging import connect_broker
from dcicflix_shared.middleware import RequestIdMiddleware
from dcicflix_shared.mongo import connect_mongo

settings = Settings()
setup_logging(settings.service_name, settings.log_level)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    mongo = await connect_mongo(settings.mongo_uri)
    try:
        broker = await connect_broker(settings.rabbitmq_url)
    except Exception:
        await mongo.close()
        raise
    db = mongo[settings.mongo_db]
    app.state.db = db
    app.state.broker = broker
    app.state.model = None

    coordinator = LifecycleCoordinator(
        app=app,
        db=db,
        broker=broker,
        models_dir=Path(settings.models_dir),
        service_name=settings.service_name,
        retrain_every=settings.retrain_every_interactions,
        retrain_interval_s=settings.retrain_interval_s,
    )
    try:
        await coordinator.start()
        logger.info("recommender started")
        yield
    finally:
        await coordinator.stop()
        await broker.close()
        await mongo.close()


app = FastAPI(title="DCIC-Flix26 recommender", lifespan=lifespan)
app.state.model = None
app.add_middleware(RequestIdMiddleware)
register_error_handlers(app)
app.include_router(health.router)
app.include_router(recommendations.router)
