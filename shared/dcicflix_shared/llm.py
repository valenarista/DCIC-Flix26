"""Cliente LLM compartido por curator y assistant (PLAN.md §6.3).

Habla la API de chat compatible con OpenAI que expone Ollama, así un proveedor externo
solo cambia `LLM_BASE_URL` (D2). Pide la salida con el JSON schema del modelo Pydantic,
la valida, reintenta y guarda en `llm_cache` lo que validó."""

import asyncio
import contextlib
import hashlib
import json
import logging
from datetime import UTC, datetime

import httpx
from pydantic import BaseModel, ValidationError
from pymongo.asynchronous.collection import AsyncCollection
from pymongo.asynchronous.database import AsyncDatabase

from dcicflix_shared.config import LlmSettings
from dcicflix_shared.contracts.llm import LlmCacheEntry
from dcicflix_shared.retry import retry_with_backoff

CACHE_COLLECTION = "llm_cache"
INVALID_RESPONSE_RETRIES = 2
TRANSPORT_ATTEMPTS = 3

logger = logging.getLogger(__name__)


class LlmError(Exception):
    """El proveedor rechazó el pedido (modelo inexistente, key inválida, etc.)."""


class LlmUnavailableError(LlmError):
    """El proveedor no respondió después de los reintentos."""


class LlmInvalidResponseError(LlmError):
    """Ninguna respuesta validó contra el esquema pedido."""


class _RetryableStatusError(Exception):
    pass


def cache_key(task: str, model: str, prompt_version: int, system: str, user: str) -> str:
    # El system prompt entra al hash aunque exista prompt_version: si alguien cambia el
    # few-shot y se olvida de subir la versión, no se reusan respuestas del prompt viejo.
    material = json.dumps([task, model, prompt_version, system, user], ensure_ascii=False)
    return hashlib.sha256(material.encode()).hexdigest()


class LlmClient:
    def __init__(
        self,
        http: httpx.AsyncClient,
        model: str,
        cache: AsyncCollection | None,
        max_concurrency: int | None = None,
    ) -> None:
        self._http = http
        self._model = model
        self._cache = cache
        # Limita solo los pedidos al proveedor: una respuesta cacheada no hace cola detrás
        # de las inferencias en curso. Lo usa el assistant, que atiende pedidos
        # concurrentes; el curator acota la concurrencia por su cuenta.
        self._slots = asyncio.Semaphore(max_concurrency) if max_concurrency else None

    @classmethod
    def from_settings(
        cls,
        settings: LlmSettings,
        db: AsyncDatabase | None,
        max_concurrency: int | None = None,
    ) -> "LlmClient":
        headers = {}
        if settings.llm_api_key is not None:
            headers["Authorization"] = f"Bearer {settings.llm_api_key.get_secret_value()}"
        http = httpx.AsyncClient(
            base_url=settings.llm_base_url, headers=headers, timeout=settings.llm_timeout_s
        )
        cache = db[CACHE_COLLECTION] if db is not None else None
        return cls(http, settings.llm_model, cache, max_concurrency)

    @property
    def model(self) -> str:
        return self._model

    async def aclose(self) -> None:
        await self._http.aclose()

    async def complete[T: BaseModel](
        self,
        response_model: type[T],
        *,
        task: str,
        prompt_version: int,
        system: str,
        user: str,
    ) -> T:
        key = cache_key(task, self._model, prompt_version, system, user)
        cached = await self._read_cache(key, response_model)
        if cached is not None:
            return cached

        payload = {
            "model": self._model,
            "temperature": 0,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": response_model.__name__,
                    "schema": response_model.model_json_schema(),
                    "strict": True,
                },
            },
        }
        for attempt in range(1, INVALID_RESPONSE_RETRIES + 2):
            async with self._slots or contextlib.nullcontext():
                content = await self._chat(payload)
            try:
                parsed = response_model.model_validate_json(content)
            except ValidationError as exc:
                logger.warning(
                    "llm response for %s failed validation (attempt %d/%d): %d errors",
                    task,
                    attempt,
                    INVALID_RESPONSE_RETRIES + 1,
                    exc.error_count(),
                )
                continue
            await self._write_cache(key, task, prompt_version, parsed)
            return parsed
        raise LlmInvalidResponseError(f"{task}: no valid response from {self._model}")

    async def _chat(self, payload: dict) -> str:
        async def post() -> httpx.Response:
            response = await self._http.post("/v1/chat/completions", json=payload)
            if response.status_code == 429 or response.status_code >= 500:
                raise _RetryableStatusError(f"HTTP {response.status_code}")
            return response

        try:
            response = await retry_with_backoff(
                post,
                description="LLM",
                retry_on=(httpx.TransportError, _RetryableStatusError),
                attempts=TRANSPORT_ATTEMPTS,
            )
        except (httpx.TransportError, _RetryableStatusError) as exc:
            raise LlmUnavailableError(f"{self._model}: {exc!r}") from exc
        if response.is_error:
            raise LlmError(f"{self._model}: HTTP {response.status_code}: {response.text[:200]}")
        try:
            return response.json()["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise LlmError(f"{self._model}: unexpected response shape") from exc

    async def _read_cache[T: BaseModel](self, key: str, response_model: type[T]) -> T | None:
        if self._cache is None:
            return None
        document = await self._cache.find_one({"_id": key})
        if document is None:
            return None
        try:
            return response_model.model_validate(LlmCacheEntry.model_validate(document).response)
        except ValidationError:
            # El esquema de respuesta cambió sin subir prompt_version: se vuelve a inferir
            # y la entrada se reemplaza.
            logger.warning("llm cache entry %s no longer validates, ignoring it", key)
            return None

    async def _write_cache(
        self, key: str, task: str, prompt_version: int, parsed: BaseModel
    ) -> None:
        if self._cache is None:
            return
        entry = LlmCacheEntry(
            id=key,
            task=task,
            model=self._model,
            prompt_version=prompt_version,
            response=parsed.model_dump(mode="json"),
            created_at=datetime.now(UTC),
        )
        document = {"_id": key, **entry.model_dump(exclude={"id"})}
        await self._cache.replace_one({"_id": key}, document, upsert=True)
