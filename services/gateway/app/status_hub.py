"""Estado del sistema en vivo (PLAN.md §4.1, §4.3).

La verdad está en `system_state`; los eventos de RabbitMQ solo avisan que conviene volver a
leerla. Un único proceso por gateway la lee, sondea al recomendador y reparte el resultado a
todos los clientes conectados, así 100 pestañas abiertas no son 100 lecturas a Mongo."""

import asyncio
import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from uuid import uuid4

import httpx
from aio_pika.abc import AbstractIncomingMessage, AbstractRobustChannel
from pymongo.asynchronous.database import AsyncDatabase

from app.status import Phase, StatusResponse, build_status, derive_phase
from dcicflix_shared.messaging import EVENTS_EXCHANGE
from dcicflix_shared.state import read_state

# Respaldo por si se pierde un evento (broker reiniciado, cola recreada) y única forma de
# notar que el recomendador dejó de responder: eso no genera ningún evento.
POLL_INTERVAL_S = 5.0
# En un warm start el gateway arranca antes de que el recomendador abra el puerto y el
# `ready` de `system_state` es de la corrida anterior: con el sondeo de 5 s la interfaz
# mostraba "El recomendador no responde" ~6 s en cada arranque.
DEGRADED_POLL_INTERVAL_S = 1.0
# Aun sondeando cada 1 s, si el primer sondeo caía justo antes de que el recomendador abriera
# el puerto se veía un DEGRADED de ~1 s en uno de cada tres warm starts. Hasta que responda
# por primera vez (y dentro de este margen) se muestra que el modelo se está cargando.
STARTUP_GRACE_S = 15.0
EVENT_KEYS = ("catalog.#", "curation.#", "recommender.#")

logger = logging.getLogger(__name__)


class StatusHub:
    def __init__(
        self,
        db: AsyncDatabase,
        recommender: httpx.AsyncClient,
        *,
        poll_interval_s: float = POLL_INTERVAL_S,
        degraded_poll_interval_s: float = DEGRADED_POLL_INTERVAL_S,
        startup_grace_s: float = STARTUP_GRACE_S,
    ) -> None:
        self._db = db
        self._recommender = recommender
        self._poll_interval_s = poll_interval_s
        self._degraded_poll_interval_s = degraded_poll_interval_s
        self._grace_ends_at = time.monotonic() + startup_grace_s
        self._recommender_answered = False
        self._wake = asyncio.Event()
        self._subscribers: set[asyncio.Queue[StatusResponse]] = set()
        self._task: asyncio.Task[None] | None = None
        self.current: StatusResponse | None = None

    async def start(self, channel: AbstractRobustChannel) -> None:
        # La cola es exclusiva de esta instancia y se borra sola al cerrar la conexión.
        queue = await channel.declare_queue(
            f"gateway.status.{uuid4().hex[:8]}", exclusive=True, auto_delete=True
        )
        for key in EVENT_KEYS:
            await queue.bind(EVENTS_EXCHANGE, key)
        await queue.consume(self._on_event, no_ack=True)
        await self.refresh()
        self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            with suppress(asyncio.CancelledError):
                await self._task

    async def _on_event(self, _: AbstractIncomingMessage) -> None:
        self._wake.set()

    async def _run(self) -> None:
        while True:
            with suppress(TimeoutError):
                await asyncio.wait_for(self._wake.wait(), self._interval())
            self._wake.clear()
            try:
                await self.refresh()
            except Exception:
                # Mongo caído un rato no debe matar el hilo: se sigue mostrando el último estado.
                logger.warning("status refresh failed", exc_info=True)

    def _interval(self) -> float:
        if self.current is not None and (
            self.current.phase is Phase.DEGRADED or self._starting_up()
        ):
            return self._degraded_poll_interval_s
        return self._poll_interval_s

    async def refresh(self) -> StatusResponse:
        state = await read_state(self._db)
        alive: bool | None = True
        if derive_phase(state) is Phase.READY:
            alive = await self._recommender_responds()
            self._recommender_answered |= alive
            if not alive and self._starting_up():
                alive = None
        status = build_status(state, recommender_alive=alive)
        if status != self.current:
            self.current = status
            self._publish(status)
        return status

    def _starting_up(self) -> bool:
        return not self._recommender_answered and time.monotonic() < self._grace_ends_at

    async def _recommender_responds(self) -> bool:
        try:
            return (await self._recommender.get("/ready")).status_code == 200
        except httpx.HTTPError:
            return False

    def _publish(self, status: StatusResponse) -> None:
        for queue in self._subscribers:
            if queue.full():
                queue.get_nowait()
            queue.put_nowait(status)

    @asynccontextmanager
    async def subscribe(self) -> AsyncIterator[asyncio.Queue[StatusResponse]]:
        """La cola arranca con el estado actual y después recibe solo los cambios; si un
        cliente lento se atrasa, conserva el más reciente y descarta el intermedio."""
        queue: asyncio.Queue[StatusResponse] = asyncio.Queue(maxsize=1)
        if self.current is not None:
            queue.put_nowait(self.current)
        self._subscribers.add(queue)
        try:
            yield queue
        finally:
            self._subscribers.discard(queue)
