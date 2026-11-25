import time
from collections.abc import Awaitable, Callable, Hashable


class TtlCache:
    """Resultados que se piden seguido y cambian poco (géneros, lista de usuarios). La
    clave incluye la versión del catálogo, así que una curación nueva no sirve datos viejos."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._items: dict[Hashable, tuple[float, object]] = {}

    async def get[T](self, key: Hashable, loader: Callable[[], Awaitable[T]], ttl_s: float) -> T:
        entry = self._items.get(key)
        if entry and entry[0] > self._clock():
            return entry[1]
        value = await loader()
        self._items[key] = (self._clock() + ttl_s, value)
        return value
