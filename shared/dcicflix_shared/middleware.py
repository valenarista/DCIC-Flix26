import logging
from collections.abc import Awaitable, Callable, MutableMapping
from typing import Any
from uuid import uuid4

from dcicflix_shared.logging import correlation_id_var

# Middleware ASGI puro (sin starlette) para que shared no dependa de un framework web.
# Se registra con `app.add_middleware(RequestIdMiddleware)`.

Scope = MutableMapping[str, Any]
Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]
ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]

REQUEST_ID_HEADER = "X-Request-ID"
QUIET_PATHS = {"/health", "/ready"}

_HEADER_KEY = REQUEST_ID_HEADER.lower().encode("latin-1")

logger = logging.getLogger(__name__)


class RequestIdMiddleware:
    """Propaga X-Request-ID (o genera uno), lo deja en correlation_id_var y loguea la request."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        incoming = dict(scope.get("headers", [])).get(_HEADER_KEY, b"").decode("latin-1")
        request_id = incoming[:64] or uuid4().hex
        encoded_id = request_id.encode("latin-1")
        path = scope.get("path", "")

        async def send_with_request_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                level = logging.DEBUG if path in QUIET_PATHS else logging.INFO
                logger.log(level, "%s %s %d", scope.get("method"), path, message["status"])
                headers = [h for h in message.get("headers", []) if h[0].lower() != _HEADER_KEY]
                headers.append((_HEADER_KEY, encoded_id))
                message["headers"] = headers
            await send(message)

        token = correlation_id_var.set(request_id)
        try:
            await self.app(scope, receive, send_with_request_id)
        finally:
            correlation_id_var.reset(token)
