"""Orquestación del pipeline RAG del chat cinéfilo en streaming SSE (PLAN.md §8)."""

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator, Coroutine
from typing import Any

import httpx
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import PyMongoError

from app.chat.citations import CitationStreamFilter, extract_cited_movies
from app.chat.prompts import (
    GENERATION_MAX_TOKENS,
    GENERATION_TEMPERATURE,
    INTENT_PROMPT_VERSION,
    INTENT_SYSTEM_PROMPT,
    INTENT_TASK,
    build_generation_messages,
    build_intent_user_prompt,
    fallback_intent,
    normalize_intent,
)
from app.chat.retriever import ChatRetriever
from app.chat.schemas import ChatIntent, RetrievalResult
from dcicflix_shared.contracts.assistant import (
    ChatDoneEvent,
    ChatErrorEvent,
    ChatRequest,
    ChatStatusEvent,
    ChatTokenEvent,
    format_sse,
)
from dcicflix_shared.llm import (
    LlmClient,
    LlmError,
    LlmInvalidResponseError,
    LlmUnavailableError,
)

# nginx corta conexiones inactivas a los 60 s: un comentario SSE periódico mantiene vivo
# el stream mientras Ollama carga el modelo o procesa el prompt en CPU.
HEARTBEAT_S = 15.0
HEARTBEAT_FRAME = ": heartbeat\n\n"

logger = logging.getLogger(__name__)


async def _await_with_heartbeats[T](
    coro: Coroutine[Any, Any, T], heartbeat_s: float
) -> AsyncIterator[str | tuple[str, T]]:
    task = asyncio.create_task(coro)
    try:
        while not task.done():
            done, _ = await asyncio.wait({task}, timeout=heartbeat_s)
            if not done:
                yield HEARTBEAT_FRAME
        yield ("result", task.result())
    finally:
        if not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task


async def _stream_with_heartbeats(
    source: AsyncIterator[str], heartbeat_s: float
) -> AsyncIterator[tuple[str, str]]:
    async with contextlib.aclosing(source) as stream:
        while True:
            step = asyncio.create_task(anext(stream))
            try:
                while not step.done():
                    done, _ = await asyncio.wait({step}, timeout=heartbeat_s)
                    if not done:
                        yield ("heartbeat", HEARTBEAT_FRAME)
                try:
                    token = step.result()
                except StopAsyncIteration:
                    return
                yield ("token", token)
            finally:
                if not step.done():
                    step.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await step


class ChatService:
    def __init__(
        self,
        llm: LlmClient,
        db: AsyncDatabase,
        recommender: httpx.AsyncClient,
        *,
        heartbeat_s: float = HEARTBEAT_S,
    ) -> None:
        self._llm = llm
        self._retriever = ChatRetriever(db, recommender)
        self._heartbeat_s = heartbeat_s

    async def stream_reply(self, request: ChatRequest) -> AsyncIterator[str]:
        yield format_sse("status", ChatStatusEvent(stage="analyzing"))

        try:
            catalog_genres = await self._retriever.catalog_genres()
            intent: ChatIntent | None = None
            async for item in _await_with_heartbeats(
                self._extract_intent(request, catalog_genres), self._heartbeat_s
            ):
                if isinstance(item, tuple):
                    intent = item[1]
                else:
                    yield item
        except PyMongoError as exc:
            logger.error("chat genre lookup failed: %s", type(exc).__name__)
            yield format_sse(
                "error",
                ChatErrorEvent(
                    code="CATALOG_UNAVAILABLE",
                    message="No se pudo consultar el catálogo en este momento",
                ),
            )
            return
        except LlmUnavailableError as exc:
            logger.error("chat intent failed, llm unavailable: %s", exc)
            yield format_sse(
                "error",
                ChatErrorEvent(
                    code="LLM_UNAVAILABLE",
                    message="El modelo de lenguaje no está disponible",
                ),
            )
            return
        except LlmError as exc:
            logger.error("chat intent failed, llm rejected the request: %s", exc)
            yield format_sse(
                "error",
                ChatErrorEvent(
                    code="LLM_ERROR",
                    message="El modelo de lenguaje rechazó el pedido",
                ),
            )
            return

        assert intent is not None
        if intent.intent == "other":
            retrieval = RetrievalResult(candidates=[], missing_titles=[])
        else:
            yield format_sse("status", ChatStatusEvent(stage="searching"))
            try:
                retrieval = await self._retriever.retrieve(intent, user_id=request.user_id)
            except PyMongoError as exc:
                logger.error("chat retrieval failed: %s", type(exc).__name__)
                yield format_sse(
                    "error",
                    ChatErrorEvent(
                        code="CATALOG_UNAVAILABLE",
                        message="No se pudo consultar el catálogo en este momento",
                    ),
                )
                return
            if retrieval.degraded:
                logger.info("chat retrieval degraded to mongodb")

        yield format_sse("status", ChatStatusEvent(stage="generating"))
        messages = build_generation_messages(request.message, request.history, intent, retrieval)
        citation_filter = CitationStreamFilter()
        stream = self._llm.stream(
            messages, temperature=GENERATION_TEMPERATURE, max_tokens=GENERATION_MAX_TOKENS
        )
        try:
            async for kind, payload in _stream_with_heartbeats(stream, self._heartbeat_s):
                if kind == "heartbeat":
                    yield payload
                elif visible := citation_filter.feed(payload):
                    yield format_sse("token", ChatTokenEvent(text=visible))
        except LlmUnavailableError as exc:
            logger.error("chat generation interrupted, llm unavailable: %s", exc)
            yield format_sse(
                "error",
                ChatErrorEvent(
                    code="LLM_UNAVAILABLE",
                    message="Se interrumpió la conexión con el modelo de lenguaje",
                ),
            )
            return
        except LlmError as exc:
            logger.error("chat generation failed, llm error: %s", exc)
            yield format_sse(
                "error",
                ChatErrorEvent(
                    code="LLM_ERROR",
                    message="El modelo de lenguaje respondió con un error",
                ),
            )
            return

        if tail := citation_filter.finish():
            yield format_sse("token", ChatTokenEvent(text=tail))

        cited = extract_cited_movies(citation_filter.full_text, retrieval.candidates)
        yield format_sse(
            "done",
            ChatDoneEvent(
                movie_ids=[movie.id for movie in cited],
                movies=[movie.to_chat_movie() for movie in cited],
            ),
        )

    async def _extract_intent(self, request: ChatRequest, catalog_genres: set[str]) -> ChatIntent:
        prompt = build_intent_user_prompt(request.message, request.history)
        try:
            raw = await self._llm.complete(
                ChatIntent,
                task=INTENT_TASK,
                prompt_version=INTENT_PROMPT_VERSION,
                system=INTENT_SYSTEM_PROMPT,
                user=prompt,
            )
        except LlmInvalidResponseError:
            logger.warning("chat intent returned invalid json, using deterministic fallback")
            return fallback_intent(request.message, catalog_genres)
        return normalize_intent(raw, request.message, catalog_genres, request.history)
