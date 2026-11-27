import asyncio
import logging
import signal

from app.config import Settings
from app.dead_letters import watch_dead_letters
from app.handlers.interactions import InteractionHandler
from app.heartbeat import keep_beating
from dcicflix_shared.logging import setup_logging
from dcicflix_shared.messaging import (
    INGEST_DLQ,
    INGEST_QUEUE,
    connect_broker,
    consume_queue,
    declare_topology,
    open_channel,
)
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
    consume_channel = await open_channel(broker, prefetch=settings.prefetch)
    publish_channel = await open_channel(broker)
    await declare_topology(consume_channel)
    handler = InteractionHandler(
        mongo[settings.mongo_db],
        publish_channel,
        service_name=settings.service_name,
        retry_delay_s=settings.retry_delay_s,
        curation_poll_s=settings.curation_poll_s,
    )
    await consume_queue(consume_channel, INGEST_QUEUE, handler)
    heartbeat = asyncio.create_task(keep_beating(broker))
    dead_letters = await publish_channel.declare_queue(INGEST_DLQ, passive=True)
    watcher = asyncio.create_task(watch_dead_letters(dead_letters, settings.dead_letter_check_s))
    logger.info("ingest-worker started")
    try:
        await stop.wait()
    finally:
        heartbeat.cancel()
        watcher.cancel()
        await broker.close()
        await mongo.close()


if __name__ == "__main__":
    asyncio.run(main())
