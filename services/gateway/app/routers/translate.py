"""Proxy de `POST /api/translate` hacia el assistant (PLAN.md §5.1 y §8)."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import APIRouter, Depends, FastAPI, Request
from pydantic import ValidationError

from app.config import Settings
from app.errors import ApiError
from app.gating import RETRY_AFTER_SECONDS, require_feature
from dcicflix_shared.contracts.assistant import TranslateRequest, TranslateResponse
from dcicflix_shared.logging import correlation_id_var
from dcicflix_shared.middleware import REQUEST_ID_HEADER

# nginx corta a los 60 s de espera por el upstream: cortar antes permite responder un
# error con formato en lugar del 504 en HTML de nginx.
ASSISTANT_TIMEOUT = httpx.Timeout(55.0, connect=0.5)
# El assistant responde 503 si Ollama no está y 502 si el modelo rechazó el pedido:
# esos errores ya tienen el formato de la API y se pasan tal cual.
FORWARDED_STATUSES = {502, 503}

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    async with httpx.AsyncClient(
        base_url=Settings().assistant_url, timeout=ASSISTANT_TIMEOUT
    ) as client:
        app.state.assistant_client = client
        yield


router = APIRouter(prefix="/api", tags=["assistant"], lifespan=lifespan)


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
    "/translate",
    dependencies=[
        Depends(
            require_feature(
                "translation", "La traducción se habilita cuando el catálogo está curado"
            )
        )
    ],
)
async def translate(body: TranslateRequest, request: Request) -> TranslateResponse:
    client: httpx.AsyncClient = request.app.state.assistant_client
    try:
        response = await client.post(
            "/translate",
            content=body.model_dump_json(),
            headers={
                "Content-Type": "application/json",
                REQUEST_ID_HEADER: correlation_id_var.get() or "",
            },
        )
    # Solo la espera de la respuesta es "tarda": con el contenedor del assistant parado la
    # conexión vence por ConnectTimeout, que también es un TimeoutException. El assistant
    # termina la inferencia aunque el gateway corte y la deja en caché: reintentar sirve.
    except httpx.ReadTimeout as exc:
        logger.warning("assistant timed out translating %d items", len(body.items))
        raise ApiError(
            504, "TRANSLATION_TIMEOUT", "La traducción tardó demasiado, intentá de nuevo"
        ) from exc
    except httpx.HTTPError as exc:
        logger.warning("assistant unreachable (%s)", exc.__class__.__name__)
        raise ApiError(
            503,
            "ASSISTANT_UNAVAILABLE",
            "El servicio de traducción no está disponible",
            headers={"Retry-After": RETRY_AFTER_SECONDS},
        ) from exc

    if response.status_code == 200:
        try:
            return TranslateResponse.model_validate_json(response.content)
        except ValidationError:
            logger.error("assistant returned an invalid translation payload")
    elif response.status_code in FORWARDED_STATUSES and (error := _forwarded_error(response)):
        raise error
    else:
        logger.error("assistant answered status %d", response.status_code)
    raise ApiError(502, "ASSISTANT_ERROR", "El servicio de traducción respondió con un error")
