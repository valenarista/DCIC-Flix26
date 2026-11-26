import asyncio
from pathlib import Path

from aio_pika.abc import AbstractRobustConnection

# El healthcheck de docker-compose.yml lee este archivo: sin HTTP en el worker, su mtime
# es la señal de vida. Solo se actualiza con la conexión al broker activa.
HEARTBEAT_FILE = Path("/tmp/ingest-worker.heartbeat")
HEARTBEAT_INTERVAL_S = 10.0


def beat(broker: AbstractRobustConnection, path: Path = HEARTBEAT_FILE) -> None:
    if broker.connected.is_set():
        path.touch()


async def keep_beating(broker: AbstractRobustConnection) -> None:
    while True:
        beat(broker)
        await asyncio.sleep(HEARTBEAT_INTERVAL_S)
