import asyncio
import json
from collections.abc import AsyncIterator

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

MOVIE_ID = "573a1390f29313caabcd4135"
BODY = {
    "message": "Recomendame ciencia ficción de los 90",
    "history": [{"role": "user", "content": "Hola"}],
    "user_id": "usr_0042",
}


class FakeCollection:
    def __init__(self, docs: list[dict]) -> None:
        self._docs = docs

    async def find_one(self, query: dict) -> dict | None:
        return next((dict(d) for d in self._docs if d["_id"] == query["_id"]), None)


class FakeDatabase:
    def __init__(self, state: dict) -> None:
        self.system_state = FakeCollection([state])


class FakeUpstreamStream(httpx.AsyncByteStream):
    def __init__(self, chunks: list[bytes], *, fail_after: int | None = None) -> None:
        self._chunks = chunks
        self._fail_after = fail_after
        self.closed = False

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for index, chunk in enumerate(self._chunks):
            if self._fail_after is not None and index == self._fail_after:
                raise httpx.ReadError("upstream reset")
            yield chunk

    async def aclose(self) -> None:
        self.closed = True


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


def _assistant_stream(calls, stream: FakeUpstreamStream):
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(
            200,
            headers={"Content-Type": "text/event-stream"},
            stream=stream,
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


def test_chat_is_proxied_as_sse_with_request_id_and_headers(calls):
    chunks = [
        b'event: status\ndata: {"stage":"searching"}\n\n',
        b'event: token\ndata: {"text":"Te recomiendo The Matrix."}\n\n',
        f'event: done\ndata: {{"movie_ids":["{MOVIE_ID}"],"movies":[]}}\n\n'.encode(),
    ]
    stream = FakeUpstreamStream(chunks)
    client = _client(READY, _assistant_stream(calls, stream))

    response = client.post("/api/chat", json=BODY, headers={"X-Request-ID": "req-chat-7"})

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["cache-control"] == "no-cache"
    assert response.headers["x-accel-buffering"] == "no"
    assert response.text == b"".join(chunks).decode()
    assert stream.closed
    assert calls[0].url.path == "/chat"
    assert calls[0].headers["X-Request-ID"] == "req-chat-7"
    assert json.loads(calls[0].content) == BODY


@pytest.mark.parametrize("state", [CURATING, INDEXING], ids=["curating", "indexing"])
def test_chat_is_blocked_before_ready_without_calling_assistant(state, calls):
    stream = FakeUpstreamStream([])
    client = _client(state, _assistant_stream(calls, stream))

    response = client.post("/api/chat", json=BODY)

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "CATALOG_NOT_READY"
    assert response.headers["Retry-After"] == "10"
    assert calls == []


def test_invalid_chat_request_never_reaches_assistant(calls):
    stream = FakeUpstreamStream([])
    client = _client(READY, _assistant_stream(calls, stream))

    response = client.post("/api/chat", json={"message": "   "})

    assert response.status_code == 422
    assert calls == []


@pytest.mark.parametrize(("status_code", "code"), [(503, "LLM_UNAVAILABLE"), (502, "LLM_ERROR")])
def test_assistant_errors_before_stream_are_forwarded(status_code, code):
    payload = {"error": {"code": code, "message": "El modelo de lenguaje no responde"}}
    client = _client(READY, _assistant_answers(status_code, payload))

    response = client.post("/api/chat", json=BODY)

    assert response.status_code == status_code
    assert response.json() == payload
    assert ("Retry-After" in response.headers) == (status_code == 503)


@pytest.mark.parametrize("error", [httpx.ConnectError, httpx.ConnectTimeout])
def test_unreachable_assistant_is_503_with_retry_after(error):
    client = _client(READY, _assistant_raises(error))

    response = client.post("/api/chat", json=BODY)

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "ASSISTANT_UNAVAILABLE"
    assert response.headers["Retry-After"] == "10"


def test_slow_assistant_opening_stream_is_504():
    client = _client(READY, _assistant_raises(httpx.ReadTimeout))

    response = client.post("/api/chat", json=BODY)

    assert response.status_code == 504
    assert response.json()["error"]["code"] == "CHAT_TIMEOUT"


@pytest.mark.parametrize(
    ("status_code", "payload"),
    [(500, {"detail": "Internal Server Error"}), (503, "down")],
)
def test_unexpected_assistant_status_is_502(status_code, payload):
    client = _client(READY, _assistant_answers(status_code, payload))

    response = client.post("/api/chat", json=BODY)

    assert response.status_code == 502
    assert response.json()["error"]["code"] == "ASSISTANT_ERROR"


def test_mid_stream_disconnect_emits_sse_error_event_and_closes_upstream(calls):
    stream = FakeUpstreamStream(
        [b'event: token\ndata: {"text":"Parcial"}\n\n', b"never"], fail_after=1
    )
    client = _client(READY, _assistant_stream(calls, stream))

    response = client.post("/api/chat", json=BODY)

    assert response.status_code == 200
    assert 'event: token\ndata: {"text":"Parcial"}\n\n' in response.text
    assert "event: error\n" in response.text
    assert "CHAT_STREAM_INTERRUPTED" in response.text
    assert stream.closed
