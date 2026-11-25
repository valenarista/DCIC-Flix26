import asyncio
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import app

READY = {
    "_id": "pipeline",
    "curation": {"status": "done"},
    "catalog": {"active": "clean", "version": "cur-1"},
    "recommender": {"status": "ready", "catalog_version": "cur-1"},
}
INDEXING = {**READY, "recommender": {"status": "training", "catalog_version": "cur-1"}}
CURATING = {"_id": "pipeline", "curation": {"status": "running"}}

BODY = {
    "items": [
        {"key": "plot", "text": "A group of bandits rob a train."},
        {"key": "rev_1", "text": "Great movie."},
    ],
    "target_lang": "es",
}


class FakeCollection:
    def __init__(self, docs: list[dict]) -> None:
        self._docs = docs

    async def find_one(self, query: dict) -> dict | None:
        return next((dict(d) for d in self._docs if d["_id"] == query["_id"]), None)


class FakeDatabase:
    def __init__(self, state: dict) -> None:
        self.system_state = FakeCollection([state])


@pytest.fixture(autouse=True)
def _cleanup_app_state():
    yield
    client = getattr(app.state, "assistant_client", None)
    if client is not None:
        asyncio.run(client.aclose())
    app.state.db = None
    app.state.assistant_client = None


@pytest.fixture
def calls():
    return []


def _client(state: dict, handler) -> TestClient:
    app.state.db = FakeDatabase(state)
    app.state.assistant_client = httpx.AsyncClient(
        base_url="http://assistant:8000", transport=httpx.MockTransport(handler)
    )
    return TestClient(app)


def _assistant_ok(calls):
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(
            200,
            json={
                "target_lang": "es",
                "items": [{"key": "plot", "text": "Un grupo de bandidos asalta un tren."}],
            },
        )

    return handler


def _assistant_answers(status_code: int, payload: object):
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code, json=payload)

    return handler


def _assistant_raises(error: type[httpx.TransportError]):
    def handler(request: httpx.Request) -> httpx.Response:
        raise error("boom", request=request)

    return handler


def test_translation_is_proxied_with_request_id(calls):
    client = _client(READY, _assistant_ok(calls))

    response = client.post("/api/translate", json=BODY, headers={"X-Request-ID": "req-9"})

    assert response.status_code == 200
    assert response.json() == {
        "target_lang": "es",
        "items": [{"key": "plot", "text": "Un grupo de bandidos asalta un tren."}],
    }
    assert calls[0].url.path == "/translate"
    assert calls[0].headers["X-Request-ID"] == "req-9"
    assert json.loads(calls[0].content) == BODY


def test_translation_opens_while_indexing(calls):
    client = _client(INDEXING, _assistant_ok(calls))

    assert client.post("/api/translate", json=BODY).status_code == 200


def test_translation_is_blocked_while_curating_without_calling_the_assistant(calls):
    client = _client(CURATING, _assistant_ok(calls))

    response = client.post("/api/translate", json=BODY)

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "CATALOG_NOT_READY"
    assert calls == []


def test_invalid_request_never_reaches_the_assistant(calls):
    client = _client(READY, _assistant_ok(calls))

    response = client.post("/api/translate", json={**BODY, "target_lang": "ja"})

    assert response.status_code == 422
    assert calls == []


@pytest.mark.parametrize(("status_code", "code"), [(503, "LLM_UNAVAILABLE"), (502, "LLM_ERROR")])
def test_llm_errors_from_the_assistant_are_forwarded(status_code, code):
    payload = {"error": {"code": code, "message": "El modelo de lenguaje no responde"}}
    client = _client(READY, _assistant_answers(status_code, payload))

    response = client.post("/api/translate", json=BODY)

    assert response.status_code == status_code
    assert response.json() == payload
    assert ("Retry-After" in response.headers) == (status_code == 503)


@pytest.mark.parametrize("error", [httpx.ConnectError, httpx.ConnectTimeout])
def test_unreachable_assistant_is_a_503_with_retry_after(error):
    client = _client(READY, _assistant_raises(error))

    response = client.post("/api/translate", json=BODY)

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "ASSISTANT_UNAVAILABLE"
    assert response.headers["Retry-After"] == "10"


def test_slow_assistant_is_a_504():
    client = _client(READY, _assistant_raises(httpx.ReadTimeout))

    response = client.post("/api/translate", json=BODY)

    assert response.status_code == 504
    assert response.json()["error"]["code"] == "TRANSLATION_TIMEOUT"


@pytest.mark.parametrize(
    ("status_code", "payload"),
    [(200, {"items": "no"}), (500, {"detail": "Internal Server Error"}), (503, "down")],
)
def test_unexpected_assistant_answers_are_a_502(status_code, payload):
    client = _client(READY, _assistant_answers(status_code, payload))

    response = client.post("/api/translate", json=BODY)

    assert response.status_code == 502
    assert response.json()["error"]["code"] == "ASSISTANT_ERROR"
