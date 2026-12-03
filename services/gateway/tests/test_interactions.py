from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from aio_pika.exceptions import ChannelInvalidStateError, DeliveryError
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pymongo.errors import ServerSelectionTimeoutError

from app.errors import register_error_handlers
from app.main import app
from app.routers import interactions
from dcicflix_shared.contracts.messages import Envelope, InteractionSubmit

READY = {
    "_id": "pipeline",
    "curation": {"status": "done"},
    "catalog": {"active": "clean", "version": "cur-1"},
    "recommender": {"status": "ready", "catalog_version": "cur-1"},
}
INDEXING = {**READY, "recommender": {"status": "training", "catalog_version": "cur-1"}}
CURATING = {"_id": "pipeline", "curation": {"status": "running"}}

VOTE = {
    "user_id": "usr_0042",
    "movie_id": "573a1390f29313caabcd4135",
    "rating": 4,
    "text": "Gran película, el final me sorprendió.",
}


class FakeCollection:
    def __init__(self, docs: list[dict], *, broken: bool = False) -> None:
        self._docs = docs
        self._broken = broken

    async def find_one(self, query: dict) -> dict | None:
        if self._broken:
            raise ServerSelectionTimeoutError("mongo down")
        return next((dict(d) for d in self._docs if d["_id"] == query["_id"]), None)


class FakeDatabase:
    def __init__(
        self,
        state: dict,
        *,
        log: list[dict] | None = None,
        state_broken: bool = False,
        log_broken: bool = False,
    ) -> None:
        self.system_state = FakeCollection([state], broken=state_broken)
        self.interaction_log = FakeCollection(log or [], broken=log_broken)


@pytest.fixture(autouse=True)
def _cleanup_app_state():
    yield
    app.state.db = None
    app.state.status_hub = None
    app.state.channel = None


@pytest.fixture
def publish(monkeypatch):
    fake = AsyncMock()
    monkeypatch.setattr(interactions, "publish", fake)
    return fake


def _client(state: dict, **db_options) -> TestClient:
    app.state.db = FakeDatabase(state, **db_options)
    app.state.channel = object()
    return TestClient(app)


def test_vote_is_published_as_a_command_and_accepted(publish):
    client = _client(READY)

    response = client.post("/api/interactions", json=VOTE, headers={"X-Request-ID": "req-7"})

    assert response.status_code == 202
    interaction_id = response.json()["interaction_id"]
    _, exchange, routing_key, body = publish.await_args.args
    assert (exchange, routing_key) == ("dcicflix.commands", "interaction.submit")
    envelope = Envelope[InteractionSubmit].model_validate_json(body)
    assert str(envelope.payload.interaction_id) == interaction_id
    assert envelope.payload.user_id == "usr_0042"
    assert envelope.producer == "gateway"
    assert envelope.correlation_id == "req-7"
    assert publish.await_args.kwargs["correlation_id"] == "req-7"


@pytest.mark.parametrize("state", [CURATING, INDEXING])
def test_vote_is_blocked_until_the_system_is_ready(publish, state):
    client = _client(state)

    response = client.post("/api/interactions", json=VOTE)

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "CATALOG_NOT_READY"
    assert response.headers["Retry-After"] == "10"
    publish.assert_not_awaited()


def test_unreadable_state_blocks_the_vote(publish):
    client = _client(READY, state_broken=True)

    response = client.post("/api/interactions", json=VOTE)

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "STATE_UNAVAILABLE"
    publish.assert_not_awaited()


@pytest.mark.parametrize(
    "failure",
    [
        DeliveryError(None, None),
        ChannelInvalidStateError("channel closed"),
        TimeoutError(),
        ConnectionResetError(),
    ],
)
def test_unconfirmed_publish_is_a_503_not_a_202(publish, failure):
    publish.side_effect = failure
    client = _client(READY)

    response = client.post("/api/interactions", json=VOTE)

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "BROKER_UNAVAILABLE"
    assert response.headers["Retry-After"] == "10"


@pytest.mark.parametrize(
    "change",
    [
        {"rating": 0},
        {"rating": 6},
        {"text": "corto"},
        {"text": "x" * 2001},
        {"user_id": "usr_42"},
        {"user_id": "otro"},
        {"movie_id": "no-es-un-id"},
    ],
)
def test_invalid_vote_is_rejected_before_publishing(publish, change):
    client = _client(READY)

    response = client.post("/api/interactions", json={**VOTE, **change})

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    publish.assert_not_awaited()


def test_unknown_interaction_is_pending():
    interaction_id = str(uuid4())
    client = _client(READY)

    response = client.get(f"/api/interactions/{interaction_id}")

    assert response.status_code == 200
    assert response.json() == {
        "interaction_id": interaction_id,
        "status": "pending",
        "reason": None,
    }


@pytest.mark.parametrize(
    ("entry", "reason"),
    [
        ({"status": "persisted", "reason": None}, None),
        ({"status": "persisted", "reason": "SUPERSEDED"}, "SUPERSEDED"),
        ({"status": "rejected", "reason": "UNKNOWN_MOVIE"}, "UNKNOWN_MOVIE"),
    ],
)
def test_logged_interaction_reports_its_result(entry, reason):
    interaction_id = str(uuid4())
    client = _client(READY, log=[{"_id": interaction_id, **entry}])

    response = client.get(f"/api/interactions/{interaction_id}")

    assert response.json() == {
        "interaction_id": interaction_id,
        "status": entry["status"],
        "reason": reason,
    }


def test_status_can_be_polled_even_if_the_phase_regressed():
    interaction_id = str(uuid4())
    client = _client(CURATING, log=[{"_id": interaction_id, "status": "persisted"}])

    assert client.get(f"/api/interactions/{interaction_id}").json()["status"] == "persisted"


def test_malformed_interaction_id_is_a_validation_error():
    client = _client(READY)

    assert client.get("/api/interactions/no-es-uuid").status_code == 422


def test_unreadable_log_is_a_503():
    client = _client(READY, log_broken=True)

    response = client.get(f"/api/interactions/{uuid4()}")

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "STATE_UNAVAILABLE"


@pytest.mark.parametrize("path", ["/api/translate", "/api/chat"])
def test_assistant_features_are_blocked_while_curating(path):
    client = _client(CURATING)
    body = {"items": [], "target_lang": "es"} if path.endswith("translate") else {"message": "hola"}

    response = client.post(path, json=body)

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "CATALOG_NOT_READY"


def test_chat_waits_for_the_model_while_indexing():
    chat = _client(INDEXING).post("/api/chat", json={"message": "hola"})

    assert chat.status_code == 503


def test_database_outage_is_a_503_with_retry_after():
    client = _client(READY, state_broken=True)

    response = client.get("/api/movies")

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "DATABASE_UNAVAILABLE"
    assert response.headers["Retry-After"] == "10"


def test_vote_is_blocked_during_warm_start_grace_window(publish):
    class StartingHub:
        def starting_up(self) -> bool:
            return True

    app.state.status_hub = StartingHub()
    client = _client(READY)

    response = client.post("/api/interactions", json=VOTE)

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "CATALOG_NOT_READY"
    assert response.headers["Retry-After"] == "10"
    publish.assert_not_awaited()


def test_unhandled_error_returns_standard_json_500():
    broken_app = FastAPI()
    register_error_handlers(broken_app)

    @broken_app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("boom")

    response = TestClient(broken_app, raise_server_exceptions=False).get("/boom")

    assert response.status_code == 500
    assert response.json()["error"]["code"] == "INTERNAL_ERROR"
