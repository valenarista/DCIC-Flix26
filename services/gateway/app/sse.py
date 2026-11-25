from collections.abc import AsyncIterable, Iterable

from fastapi.responses import StreamingResponse

SSE_OPENAPI = {200: {"content": {"text/event-stream": {}}}}
# Sin esto nginx u otro proxy retiene el stream y el navegador lo recibe todo junto.
SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}


def sse_response(events: Iterable[str] | AsyncIterable[str]) -> StreamingResponse:
    return StreamingResponse(events, media_type="text/event-stream", headers=SSE_HEADERS)
