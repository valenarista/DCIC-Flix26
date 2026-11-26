import asyncio
from types import SimpleNamespace

from app.heartbeat import beat


def broker(connected: bool) -> SimpleNamespace:
    event = asyncio.Event()
    if connected:
        event.set()
    return SimpleNamespace(connected=event)


def test_beats_while_connected_to_the_broker(tmp_path):
    path = tmp_path / "heartbeat"
    beat(broker(connected=True), path)
    assert path.exists()


def test_stops_beating_when_the_broker_is_down(tmp_path):
    path = tmp_path / "heartbeat"
    beat(broker(connected=False), path)
    assert not path.exists()
