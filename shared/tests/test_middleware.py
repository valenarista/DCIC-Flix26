import asyncio
import logging

from dcicflix_shared.logging import correlation_id_var
from dcicflix_shared.middleware import RequestIdMiddleware


def _run(scope, response_headers=None):
    seen = {}
    sent = []

    async def app(scope, receive, send):
        seen["correlation_id"] = correlation_id_var.get()
        await send(
            {"type": "http.response.start", "status": 204, "headers": response_headers or []}
        )
        await send({"type": "http.response.body", "body": b""})

    async def receive():
        return {"type": "http.request", "body": b""}

    async def send(message):
        sent.append(message)

    asyncio.run(RequestIdMiddleware(app)(scope, receive, send))
    return seen, sent


def _http_scope(path="/x", headers=None):
    return {"type": "http", "method": "GET", "path": path, "headers": headers or []}


def _response_id(sent):
    headers = sent[0]["headers"]
    values = [v for k, v in headers if k == b"x-request-id"]
    assert len(values) == 1
    return values[0].decode()


def test_propagates_incoming_request_id():
    seen, sent = _run(_http_scope(headers=[(b"x-request-id", b"req-123")]))
    assert seen["correlation_id"] == "req-123"
    assert _response_id(sent) == "req-123"
    assert correlation_id_var.get() is None


def test_generates_id_when_missing_and_truncates_long_ones():
    seen, sent = _run(_http_scope())
    assert len(seen["correlation_id"]) == 32
    assert _response_id(sent) == seen["correlation_id"]

    seen, _ = _run(_http_scope(headers=[(b"x-request-id", b"a" * 200)]))
    assert seen["correlation_id"] == "a" * 64


def test_replaces_request_id_set_by_the_app():
    _, sent = _run(
        _http_scope(headers=[(b"x-request-id", b"req-1")]),
        response_headers=[(b"X-Request-ID", b"otro"), (b"content-type", b"text/plain")],
    )
    assert _response_id(sent) == "req-1"
    assert (b"content-type", b"text/plain") in sent[0]["headers"]


def test_health_logs_at_debug(caplog):
    with caplog.at_level(logging.DEBUG, logger="dcicflix_shared.middleware"):
        _run(_http_scope(path="/health"))
        _run(_http_scope(path="/movies"))
    levels = {r.getMessage(): r.levelno for r in caplog.records}
    assert levels == {"GET /health 204": logging.DEBUG, "GET /movies 204": logging.INFO}


def test_non_http_scopes_pass_through():
    called = []

    async def app(scope, receive, send):
        called.append(scope["type"])

    asyncio.run(RequestIdMiddleware(app)({"type": "lifespan"}, None, None))
    assert called == ["lifespan"]
