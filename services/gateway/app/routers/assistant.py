"""Proxy SSE de `POST /api/chat` hacia el assistant (PLAN.md §5.1 y §8)."""

import logging
from collections.abc import AsyncIterator

import httpx
from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from app.errors import ApiError
from app.gating import RETRY_AFTER_SECONDS, require_feature
from app.sse import SSE_OPENAPI, sse_response
from dcicflix_shared.contracts.assistant import ChatErrorEvent, ChatRequest, format_sse
from dcicflix_shared.logging import correlation_id_var
from dcicflix_shared.middleware import REQUEST_ID_HEADER

# El assistant manda heartbeats cada 15 s mientras espera a Ollama: 60 s por lectura solo
# vencen si el upstream quedó colgado de verdad.
CHAT_STREAM_TIMEOUT = httpx.Timeout(60.0, connect=1.0, write=10.0, pool=5.0)
FORWARDED_STATUSES = {502, 503}

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["assistant"])


def _forwarded_error(response: httpx.Response) -> ApiError | None:
    try:
        error = response.json()["error"]
        return ApiError(
            response.status_code,
            error["code"],
            error["message"],
            headers={"Retry-After": RETRY_AFTER_SECONDS} if response.status_code == 503 else None,
        )
    except (ValueError, KeyError, TypeError):
        return None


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
async def chat(body: ChatRequest, request: Request) -> StreamingResponse:
    client: httpx.AsyncClient = request.app.state.assistant_client
    upstream_request = client.build_request(
        "POST",
        "/chat",
        content=body.model_dump_json(),
        headers={
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
            REQUEST_ID_HEADER: correlation_id_var.get() or "",
        },
        timeout=CHAT_STREAM_TIMEOUT,
    )
    try:
        upstream = await client.send(upstream_request, stream=True)
    except httpx.ReadTimeout as exc:
        logger.warning("assistant timed out opening chat stream")
        raise ApiError(
            504, "CHAT_TIMEOUT", "El asistente tardó demasiado en responder, intentá de nuevo"
        ) from exc
    except httpx.HTTPError as exc:
        logger.warning("assistant unreachable for chat (%s)", exc.__class__.__name__)
        raise ApiError(
            503,
            "ASSISTANT_UNAVAILABLE",
            "El servicio de chat no está disponible",
            headers={"Retry-After": RETRY_AFTER_SECONDS},
        ) from exc

    if upstream.status_code != 200:
        try:
            await upstream.aread()
        finally:
            await upstream.aclose()
        if upstream.status_code in FORWARDED_STATUSES and (error := _forwarded_error(upstream)):
            raise error
        logger.error("assistant answered status %d on /chat", upstream.status_code)
        raise ApiError(502, "ASSISTANT_ERROR", "El servicio de chat respondió con un error")

    async def relay() -> AsyncIterator[str]:
        try:
            async for chunk in upstream.aiter_text():
                if chunk:
                    yield chunk
        except httpx.ReadTimeout:
            logger.warning("assistant chat stream timed out")
            yield format_sse(
                "error",
                ChatErrorEvent(
                    code="CHAT_TIMEOUT",
                    message="La respuesta tardó demasiado, intentá de nuevo",
                ),
            )
        except httpx.HTTPError as exc:
            logger.warning("assistant chat stream interrupted (%s)", exc.__class__.__name__)
            yield format_sse(
                "error",
                ChatErrorEvent(
                    code="CHAT_STREAM_INTERRUPTED",
                    message="Se interrumpió la conexión con el asistente",
                ),
            )
        finally:
            await upstream.aclose()

    return sse_response(relay())
