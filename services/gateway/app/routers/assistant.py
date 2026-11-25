from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse

from app import fixtures
from app.gating import require_feature
from app.schemas import ChatRequest
from app.sse import SSE_OPENAPI, sse_response
from dcicflix_shared.contracts.assistant import TranslateRequest, TranslateResponse

router = APIRouter(prefix="/api", tags=["assistant"])


@router.post(
    "/translate",
    dependencies=[
        Depends(
            require_feature(
                "translation", "La traducción se habilita cuando el catálogo está curado"
            )
        )
    ],
)
async def translate(body: TranslateRequest) -> TranslateResponse:
    return fixtures.TRANSLATION


@router.post(
    "/chat",
    response_class=StreamingResponse,
    responses=SSE_OPENAPI,
    dependencies=[
        Depends(
            require_feature(
                "chat", "El chat se habilita cuando el catálogo y el modelo están listos"
            )
        )
    ],
)
async def chat(body: ChatRequest) -> StreamingResponse:
    return sse_response(fixtures.CHAT_STREAM)
