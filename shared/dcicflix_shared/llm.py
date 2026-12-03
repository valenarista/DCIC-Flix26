"""Cliente LLM compartido por curator y assistant (PLAN.md §6.3).

Habla la API de chat compatible con OpenAI que expone Ollama, así un proveedor externo
solo cambia `LLM_BASE_URL` (D2). Pide la salida con el JSON schema del modelo Pydantic (o
en texto plano), la valida, reintenta y guarda en `llm_cache` lo que validó."""

import asyncio
import contextlib
import hashlib
import json
import logging
from collections.abc import AsyncIterator, Callable, Sequence
from datetime import UTC, datetime
from typing import Literal, TypedDict

import httpx
from pydantic import BaseModel, Field, ValidationError
from pymongo.asynchronous.collection import AsyncCollection
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import PyMongoError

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


class PlainText(BaseModel):
    """Respuesta de `complete_text`: así pasa por la misma validación y caché que el JSON."""

    text: str = Field(min_length=1)


class LlmMessage(TypedDict):
    role: Literal["system", "user", "assistant"]
    content: str


def _extract_delta(chunk: object) -> str | None:
    if not isinstance(chunk, dict):
        raise TypeError("chunk must be an object")
    choices = chunk.get("choices")
    if not choices:
        return None
    if not isinstance(choices, list) or not isinstance(choices[0], dict):
        raise TypeError("unexpected choices shape")
    delta = choices[0].get("delta")
    if not isinstance(delta, dict):
        return None
    content = delta.get("content")
    return content if isinstance(content, str) and content else None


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
        response_format = {
            "type": "json_schema",
            "json_schema": {
                "name": response_model.__name__,
                "schema": response_model.model_json_schema(),
                "strict": True,
            },
        }
        return await self._complete(
            response_model,
            response_model.model_validate_json,
            task=task,
            prompt_version=prompt_version,
            system=system,
            user=user,
            response_format=response_format,
        )

    async def complete_text(self, *, task: str, prompt_version: int, system: str, user: str) -> str:
        """Para respuestas que son texto para leer (traducciones). Con salida JSON, un
        modelo chico escribe los acentos como escapes de JSON y a veces con el código
        equivocado: "favorável" llegaba como "favor«vel" y "começa" como "comeÇa"."""
        result = await self._complete(
            PlainText,
            lambda content: PlainText(text=content.strip()),
            task=task,
            prompt_version=prompt_version,
            system=system,
            user=user,
            response_format=None,
        )
        return result.text

    async def _complete[T: BaseModel](
        self,
        response_model: type[T],
        parse: Callable[[str], T],
        *,
        task: str,
        prompt_version: int,
        system: str,
        user: str,
        response_format: dict | None,
    ) -> T:
        key = cache_key(task, self._model, prompt_version, system, user)
        cached = await self._read_cache(key, response_model)
        if cached is not None:
            return cached

        payload: dict[str, object] = {
            "model": self._model,
            "temperature": 0,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        if response_format is not None:
            payload["response_format"] = response_format
        for attempt in range(1, INVALID_RESPONSE_RETRIES + 2):
            async with self._slots or contextlib.nullcontext():
                content = await self._chat(payload)
            try:
                parsed = parse(content)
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

    async def stream(
        self,
        messages: Sequence[LlmMessage],
        *,
        temperature: float = 0.3,
        max_tokens: int | None = None,
    ) -> AsyncIterator[str]:
        """Genera texto en streaming desde `/v1/chat/completions` respetando `_slots`.

        No usa caché: está pensado para respuestas conversacionales. Solo reintenta fallos
        de transporte o 429/5xx antes de recibir el primer token."""
        payload: dict[str, object] = {
            "model": self._model,
            "temperature": temperature,
            "messages": list(messages),
            "stream": True,
        }
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens

        async with self._slots or contextlib.nullcontext():
            response = await self._open_stream(payload)
            try:
                async for chunk in self._iter_sse_deltas(response):
                    yield chunk
            finally:
                await response.aclose()

    async def _open_stream(self, payload: dict[str, object]) -> httpx.Response:
        async def send() -> httpx.Response:
            request = self._http.build_request("POST", "/v1/chat/completions", json=payload)
            response = await self._http.send(request, stream=True)
            if response.status_code == 429 or response.status_code >= 500:
                await response.aclose()
                raise _RetryableStatusError(f"HTTP {response.status_code}")
            return response

        try:
            response = await retry_with_backoff(
                send,
                description="LLM",
                retry_on=(httpx.TransportError, _RetryableStatusError),
                attempts=TRANSPORT_ATTEMPTS,
            )
        except (httpx.TransportError, _RetryableStatusError) as exc:
            raise LlmUnavailableError(f"{self._model}: {exc!r}") from exc
        if response.is_error:
            try:
                body = (await response.aread()).decode("utf-8", errors="replace")[:200]
            finally:
                await response.aclose()
            raise LlmError(f"{self._model}: HTTP {response.status_code}: {body}")
        return response

    async def _iter_sse_deltas(self, response: httpx.Response) -> AsyncIterator[str]:
        try:
            async for raw_line in response.aiter_lines():
                line = raw_line.strip()
                if not line.startswith("data:"):
                    continue
                data = line.removeprefix("data:").strip()
                if data == "[DONE]":
                    return
                try:
                    chunk = json.loads(data)
                    delta = _extract_delta(chunk)
                except (ValueError, TypeError, KeyError, IndexError) as exc:
                    raise LlmError(f"{self._model}: unexpected stream shape") from exc
                if delta:
                    yield delta
        except httpx.TransportError as exc:
            raise LlmUnavailableError(f"{self._model}: {exc!r}") from exc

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
        try:
            document = await self._cache.find_one({"_id": key})
        except PyMongoError as exc:
            # La caché es una optimización: un corte de Mongo no debe abortar la inferencia.
            logger.warning("llm cache read failed (%s), bypassing cache", type(exc).__name__)
            return None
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
        try:
            await self._cache.replace_one({"_id": key}, document, upsert=True)
        except PyMongoError as exc:
            logger.warning("llm cache write failed (%s), ignoring", type(exc).__name__)
