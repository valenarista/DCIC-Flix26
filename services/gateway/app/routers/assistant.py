from fastapi import APIRouter
from fastapi.responses import StreamingResponse

from app import fixtures
from app.schemas import ChatRequest, TranslateRequest, TranslateResponse
from app.sse import SSE_OPENAPI, sse_response

router = APIRouter(prefix="/api", tags=["assistant"])


@router.post("/translate")
async def translate(body: TranslateRequest) -> TranslateResponse:
    return fixtures.TRANSLATION


@router.post("/chat", response_class=StreamingResponse, responses=SSE_OPENAPI)
async def chat(body: ChatRequest) -> StreamingResponse:
    return sse_response(fixtures.CHAT_STREAM)
