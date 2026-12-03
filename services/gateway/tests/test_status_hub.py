import asyncio

import httpx
import pytest
from fastapi.testclient import TestClient
from pymongo.errors import ServerSelectionTimeoutError

from app.main import app
from app.routers.status import status_events
from app.status import Phase, build_status
from app.status_hub import EVENT_KEYS, StatusHub
from dcicflix_shared.state import SystemState

pytestmark = pytest.mark.anyio

CURATING = {"_id": "pipeline", "curation": {"status": "running"}}
READY = {
    "_id": "pipeline",
    "curation": {"status": "done"},
    "catalog": {"active": "clean", "version": "cur-1"},
    "recommender": {"status": "ready", "catalog_version": "cur-1"},
}


class FakeStateCollection:
    def __init__(self, state: dict) -> None:
        self.state = state
        self.broken = False

    async def find_one(self, _query: dict) -> dict:
        if self.broken:
            raise ServerSelectionTimeoutError("mongo down")
        return self.state


class FakeDatabase:
    def __init__(self, state: dict) -> None:
        self.system_state = FakeStateCollection(state)


class FakeQueue:
    def __init__(self) -> None:
        self.bindings: list[tuple[str, str]] = []
        self.callback = None

    async def bind(self, exchange: str, routing_key: str) -> None:
        self.bindings.append((exchange, routing_key))

    async def consume(self, callback, no_ack: bool) -> None:
        self.callback = callback
        assert no_ack


class FakeChannel:
    def __init__(self) -> None:
        self.queue = FakeQueue()
        self.declared: dict | None = None

    async def declare_queue(self, name: str, **options) -> FakeQueue:
        self.declared = {"name": name, **options}
        return self.queue


def recommender(*, responds: bool = True, calls: list | None = None) -> httpx.AsyncClient:
    def handler(request: httpx.Request) -> httpx.Response:
        if calls is not None:
            calls.append(request.url.path)
        if not responds:
            raise httpx.ConnectError("refused", request=request)
        return httpx.Response(200, json={"status": "ready"})

    return httpx.AsyncClient(base_url="http://recommender", transport=httpx.MockTransport(handler))


async def test_ready_state_with_a_live_recommender_is_ready():
    hub = StatusHub(FakeDatabase(READY), recommender())

    assert (await hub.refresh()).phase is Phase.READY


async def test_ready_state_with_a_dead_recommender_is_degraded_but_usable():
    hub = StatusHub(FakeDatabase(READY), recommender(responds=False), startup_grace_s=0)

    status = await hub.refresh()

    assert status.phase is Phase.DEGRADED
    assert status.features.recommendations
    assert status.features.interactions
    assert "populares" in status.message


async def test_warm_start_shows_the_model_loading_instead_of_degraded():
    hub = StatusHub(FakeDatabase(READY), recommender(responds=False))

    status = await hub.refresh()

    assert status.phase is Phase.INDEXING
    assert status.message == "Cargando el motor de recomendaciones"
    assert not status.features.recommendations


async def test_warm_start_turns_ready_as_soon_as_the_recommender_answers():
    calls = {"responds": False}

    def handler(request: httpx.Request) -> httpx.Response:
        if not calls["responds"]:
            raise httpx.ConnectError("refused", request=request)
        return httpx.Response(200)

    client = httpx.AsyncClient(
        base_url="http://recommender", transport=httpx.MockTransport(handler)
    )
    hub = StatusHub(FakeDatabase(READY), client, poll_interval_s=60, degraded_poll_interval_s=0.01)
    await hub.start(FakeChannel())
    try:
        async with hub.subscribe() as updates:
            assert updates.get_nowait().phase is Phase.INDEXING
            calls["responds"] = True
            status = await asyncio.wait_for(updates.get(), 1)
        assert status.phase is Phase.READY
    finally:
        await hub.stop()


async def test_a_recommender_that_answered_once_and_dies_is_degraded_right_away():
    calls = {"responds": True}

    def handler(request: httpx.Request) -> httpx.Response:
        if not calls["responds"]:
            raise httpx.ConnectError("refused", request=request)
        return httpx.Response(200)

    client = httpx.AsyncClient(
        base_url="http://recommender", transport=httpx.MockTransport(handler)
    )
    hub = StatusHub(FakeDatabase(READY), client)

    assert (await hub.refresh()).phase is Phase.READY
    calls["responds"] = False
    assert (await hub.refresh()).phase is Phase.DEGRADED


async def test_a_recommender_still_down_after_the_grace_period_is_degraded():
    hub = StatusHub(FakeDatabase(READY), recommender(responds=False), startup_grace_s=0.01)

    assert (await hub.refresh()).phase is Phase.INDEXING
    await asyncio.sleep(0.02)
    assert (await hub.refresh()).phase is Phase.DEGRADED


async def test_recommender_is_only_probed_when_the_state_says_ready():
    calls: list[str] = []
    hub = StatusHub(FakeDatabase(CURATING), recommender(calls=calls))

    assert (await hub.refresh()).phase is Phase.CURATING
    assert calls == []


async def test_subscriber_gets_the_current_status_then_only_changes():
    db = FakeDatabase(CURATING)
    hub = StatusHub(db, recommender())
    await hub.refresh()

    async with hub.subscribe() as updates:
        assert updates.get_nowait().phase is Phase.CURATING
        await hub.refresh()
        assert updates.empty()
        db.system_state.state = READY
        await hub.refresh()
        assert updates.get_nowait().phase is Phase.READY


async def test_slow_subscriber_keeps_only_the_latest_status():
    db = FakeDatabase(CURATING)
    hub = StatusHub(db, recommender())
    await hub.refresh()

    async with hub.subscribe() as updates:
        db.system_state.state = {**CURATING, "curation": {"status": "done"}}
        await hub.refresh()
        db.system_state.state = READY
        await hub.refresh()
        assert updates.qsize() == 1
        assert updates.get_nowait().phase is Phase.READY


async def test_start_binds_an_exclusive_queue_to_the_state_events():
    channel = FakeChannel()
    hub = StatusHub(FakeDatabase(CURATING), recommender(), poll_interval_s=60)

    await hub.start(channel)
    try:
        assert channel.declared["name"].startswith("gateway.status.")
        assert channel.declared["exclusive"] and channel.declared["auto_delete"]
        assert channel.queue.bindings == [("dcicflix.events", key) for key in EVENT_KEYS]
        assert hub.current.phase is Phase.CURATING
    finally:
        await hub.stop()


async def test_event_triggers_an_immediate_refresh_without_waiting_for_the_poll():
    db = FakeDatabase(CURATING)
    channel = FakeChannel()
    hub = StatusHub(db, recommender(), poll_interval_s=60)
    await hub.start(channel)
    try:
        async with hub.subscribe() as updates:
            updates.get_nowait()
            db.system_state.state = READY
            await channel.queue.callback(object())
            status = await asyncio.wait_for(updates.get(), 1)
        assert status.phase is Phase.READY
    finally:
        await hub.stop()


async def test_poll_notices_changes_that_have_no_event():
    db = FakeDatabase(READY)
    calls = {"responds": True}

    def handler(request: httpx.Request) -> httpx.Response:
        if not calls["responds"]:
            raise httpx.ConnectError("refused", request=request)
        return httpx.Response(200)

    client = httpx.AsyncClient(
        base_url="http://recommender", transport=httpx.MockTransport(handler)
    )
    hub = StatusHub(db, client, poll_interval_s=0.01)
    await hub.start(FakeChannel())
    try:
        async with hub.subscribe() as updates:
            assert updates.get_nowait().phase is Phase.READY
            calls["responds"] = False
            status = await asyncio.wait_for(updates.get(), 1)
        assert status.phase is Phase.DEGRADED
    finally:
        await hub.stop()


async def test_degraded_polls_faster_until_the_recommender_answers():
    calls = {"responds": False}

    def handler(request: httpx.Request) -> httpx.Response:
        if not calls["responds"]:
            raise httpx.ConnectError("refused", request=request)
        return httpx.Response(200)

    client = httpx.AsyncClient(
        base_url="http://recommender", transport=httpx.MockTransport(handler)
    )
    hub = StatusHub(
        FakeDatabase(READY),
        client,
        poll_interval_s=60,
        degraded_poll_interval_s=0.01,
        startup_grace_s=0,
    )
    await hub.start(FakeChannel())
    try:
        async with hub.subscribe() as updates:
            assert updates.get_nowait().phase is Phase.DEGRADED
            calls["responds"] = True
            status = await asyncio.wait_for(updates.get(), 1)
        assert status.phase is Phase.READY
    finally:
        await hub.stop()


async def test_refresh_failure_keeps_the_last_status_and_the_loop_alive():
    db = FakeDatabase(CURATING)
    hub = StatusHub(db, recommender(), poll_interval_s=0.01)
    await hub.start(FakeChannel())
    try:
        db.system_state.broken = True
        await asyncio.sleep(0.05)
        assert hub.current.phase is Phase.CURATING
        db.system_state.broken = False
        db.system_state.state = READY
        async with hub.subscribe() as updates:
            updates.get_nowait()
            assert (await asyncio.wait_for(updates.get(), 1)).phase is Phase.READY
    finally:
        await hub.stop()


async def test_stream_sends_the_status_first_and_heartbeats_while_idle():
    hub = StatusHub(FakeDatabase(CURATING), recommender())
    await hub.refresh()
    events = status_events(hub, heartbeat_s=0.01)

    first = await anext(events)
    heartbeat = await anext(events)
    await events.aclose()

    assert first.startswith("event: status\ndata: ")
    assert '"phase":"CURATING"' in first
    assert first.endswith("\n\n")
    assert heartbeat == ": heartbeat\n\n"
    assert not hub._subscribers


def test_status_endpoint_serves_the_hub_status_and_openapi_lists_the_stream():
    hub = StatusHub(FakeDatabase(READY), recommender())
    hub.current = build_status(SystemState.model_validate({}))
    app.state.status_hub = hub
    try:
        client = TestClient(app)
        body = client.get("/api/status").json()
    finally:
        app.state.status_hub = None

    assert body["phase"] == "CURATING"
    assert "text/event-stream" in str(app.openapi()["paths"]["/api/status/stream"])
