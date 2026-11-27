from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from app.chat.pipeline import ChatService
from dcicflix_shared.contracts.assistant import ChatRequest

SSE_OPENAPI = {200: {"content": {"text/event-stream": {}}}}
SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}

router = APIRouter(tags=["chat"])


@router.post("/chat", response_class=StreamingResponse, responses=SSE_OPENAPI)
async def chat(body: ChatRequest, request: Request) -> StreamingResponse:
    service: ChatService = request.app.state.chat
    return StreamingResponse(
        service.stream_reply(body),
        media_type="text/event-stream",
        headers=SSE_HEADERS,
    )
