import logging
from collections.abc import Awaitable, Callable
from uuid import uuid4

from fastapi import Request, Response

from dcicflix_shared.logging import correlation_id_var

REQUEST_ID_HEADER = "X-Request-ID"
QUIET_PATHS = {"/health", "/ready"}

logger = logging.getLogger(__name__)


async def request_id_middleware(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    request_id = request.headers.get(REQUEST_ID_HEADER, "")[:64] or uuid4().hex
    token = correlation_id_var.set(request_id)
    try:
        response = await call_next(request)
        level = logging.DEBUG if request.url.path in QUIET_PATHS else logging.INFO
        logger.log(level, "%s %s %d", request.method, request.url.path, response.status_code)
        response.headers[REQUEST_ID_HEADER] = request_id
        return response
    finally:
        correlation_id_var.reset(token)
