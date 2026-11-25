import asyncio
from collections.abc import AsyncIterator

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from app.sse import SSE_OPENAPI, sse_response
from app.status import StatusResponse
from app.status_hub import StatusHub

# Los proxies cierran las conexiones que pasan callados mucho tiempo.
HEARTBEAT_S = 15.0

router = APIRouter(prefix="/api", tags=["status"])


async def status_events(hub: StatusHub, heartbeat_s: float = HEARTBEAT_S) -> AsyncIterator[str]:
    async with hub.subscribe() as updates:
        while True:
            try:
                status = await asyncio.wait_for(updates.get(), heartbeat_s)
            except TimeoutError:
                yield ": heartbeat\n\n"
                continue
            yield f"event: status\ndata: {status.model_dump_json()}\n\n"


@router.get("/status")
async def get_status(request: Request) -> StatusResponse:
    hub: StatusHub = request.app.state.status_hub
    return hub.current or await hub.refresh()


@router.get("/status/stream", response_class=StreamingResponse, responses=SSE_OPENAPI)
async def status_stream(request: Request) -> StreamingResponse:
    return sse_response(status_events(request.app.state.status_hub))
