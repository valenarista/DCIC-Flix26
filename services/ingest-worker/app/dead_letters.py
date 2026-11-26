import asyncio
import logging

from aio_pika.abc import AbstractQueue
from aio_pika.exceptions import AMQPError

logger = logging.getLogger(__name__)


async def check_dead_letters(queue: AbstractQueue, previous: int) -> int:
    """Los mensajes que agotan `x-delivery-limit` los manda el broker a la DLQ sin pasar por
    el worker: sin este chequeo nadie se entera. Avisa solo cuando la cantidad cambia."""
    count = (await queue.declare()).message_count or 0
    if count != previous:
        if count:
            logger.warning("dead-letter queue %s has %d messages", queue.name, count)
        else:
            logger.info("dead-letter queue %s is empty", queue.name)
    return count


async def watch_dead_letters(queue: AbstractQueue, interval_s: float) -> None:
    count = 0
    while True:
        try:
            count = await check_dead_letters(queue, count)
        # Con el broker caído el chequeo falla; el canal robusto reconecta y se reintenta.
        except (AMQPError, RuntimeError, OSError):
            logger.debug("dead-letter check failed", exc_info=True)
        await asyncio.sleep(interval_s)
