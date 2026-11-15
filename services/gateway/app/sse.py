from collections.abc import AsyncIterator, Iterable

from fastapi.responses import StreamingResponse

SSE_OPENAPI = {200: {"content": {"text/event-stream": {}}}}


def sse_response(events: Iterable[str]) -> StreamingResponse:
    async def stream() -> AsyncIterator[str]:
        for event in events:
            yield event

    return StreamingResponse(stream(), media_type="text/event-stream")
