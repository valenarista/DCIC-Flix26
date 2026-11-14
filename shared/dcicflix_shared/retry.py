import asyncio
import logging
from collections.abc import Awaitable, Callable

logger = logging.getLogger(__name__)


async def retry_with_backoff[T](
    operation: Callable[[], Awaitable[T]],
    *,
    description: str,
    retry_on: tuple[type[Exception], ...],
    attempts: int = 30,
    base_delay: float = 0.5,
    max_delay: float = 5.0,
) -> T:
    """Reintenta con backoff exponencial: en el arranque, las dependencias pueden
    estar levantadas pero todavía no aceptar conexiones."""
    for attempt in range(1, attempts + 1):
        try:
            return await operation()
        except retry_on as exc:
            if attempt == attempts:
                raise
            delay = min(max_delay, base_delay * 2 ** (attempt - 1))
            logger.warning(
                "%s no disponible (intento %d/%d): %s; reintento en %.1fs",
                description,
                attempt,
                attempts,
                type(exc).__name__,
                delay,
            )
            await asyncio.sleep(delay)
    raise AssertionError("unreachable")
