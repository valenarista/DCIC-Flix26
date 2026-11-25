import asyncio
import json

import httpx
import pytest
from pydantic import BaseModel, ConfigDict, Field

from dcicflix_shared import llm
from dcicflix_shared.config import LlmSettings
from dcicflix_shared.llm import (
    LlmClient,
    LlmError,
    LlmInvalidResponseError,
    LlmUnavailableError,
    cache_key,
)

pytestmark = pytest.mark.anyio

# `no_backoff` reemplaza asyncio.sleep en todo el módulo asyncio, no solo en retry: los
# tests que necesitan ceder el loop usan la referencia original.
yield_to_loop = asyncio.sleep

CALL = {"task": "l01", "prompt_version": 1, "system": "rubric", "user": 'Review: "Great"'}


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture(autouse=True)
def no_backoff(monkeypatch):
    async def instant(_delay):
        return None

    monkeypatch.setattr("dcicflix_shared.retry.asyncio.sleep", instant)


class Rating(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rating: int = Field(ge=1, le=5)
    confidence: float = Field(ge=0, le=1)


class FakeCollection:
    """Lo mínimo de AsyncCollection que usa el cliente."""

    def __init__(self) -> None:
        self.docs: dict[str, dict] = {}

    async def find_one(self, query: dict) -> dict | None:
        return self.docs.get(query["_id"])

    async def replace_one(self, query: dict, document: dict, upsert: bool) -> None:
        assert upsert
        self.docs[query["_id"]] = document


def chat_response(content: str) -> httpx.Response:
    return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})


def make_client(responses: list[httpx.Response], cache=None) -> tuple[LlmClient, list[dict]]:
    requests: list[dict] = []
    pending = iter(responses)

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(request.content))
        return next(pending)

    http = httpx.AsyncClient(base_url="http://ollama", transport=httpx.MockTransport(handler))
    return LlmClient(http, "llama3.2:3b", cache), requests


async def test_valid_response_is_parsed_and_requested_with_schema():
    client, requests = make_client([chat_response('{"rating": 4, "confidence": 0.8}')])
    result = await client.complete(Rating, **CALL)
    assert result == Rating(rating=4, confidence=0.8)
    body = requests[0]
    assert body["temperature"] == 0
    assert body["model"] == "llama3.2:3b"
    assert body["response_format"]["json_schema"]["schema"] == Rating.model_json_schema()


async def test_invalid_answers_are_retried_twice_then_fail():
    client, requests = make_client([chat_response('{"rating": 9, "confidence": 1}')] * 3)
    with pytest.raises(LlmInvalidResponseError):
        await client.complete(Rating, **CALL)
    assert len(requests) == 1 + llm.INVALID_RESPONSE_RETRIES


async def test_retry_recovers_from_invalid_json():
    client, requests = make_client(
        [chat_response("not json"), chat_response('{"rating": 2, "confidence": 0.5}')]
    )
    assert (await client.complete(Rating, **CALL)).rating == 2
    assert len(requests) == 2


async def test_server_errors_are_retried():
    client, requests = make_client(
        [httpx.Response(503), chat_response('{"rating": 3, "confidence": 0.5}')]
    )
    assert (await client.complete(Rating, **CALL)).rating == 3
    assert len(requests) == 2


async def test_persistent_server_errors_raise_unavailable():
    client, requests = make_client([httpx.Response(500)] * llm.TRANSPORT_ATTEMPTS)
    with pytest.raises(LlmUnavailableError):
        await client.complete(Rating, **CALL)
    assert len(requests) == llm.TRANSPORT_ATTEMPTS


async def test_client_errors_are_not_retried():
    client, requests = make_client([httpx.Response(404, text="model not found")])
    with pytest.raises(LlmError, match="404"):
        await client.complete(Rating, **CALL)
    assert len(requests) == 1


async def test_cache_hit_skips_the_provider():
    cache = FakeCollection()
    client, requests = make_client([chat_response('{"rating": 5, "confidence": 0.9}')], cache)
    first = await client.complete(Rating, **CALL)
    second = await client.complete(Rating, **CALL)
    assert first == second
    assert len(requests) == 1
    [document] = cache.docs.values()
    assert document["task"] == "l01"
    assert document["model"] == "llama3.2:3b"
    assert document["response"] == {"rating": 5, "confidence": 0.9}


def blocking_client(
    release: asyncio.Event, cache=None, max_concurrency: int = 1
) -> tuple[LlmClient, list[int]]:
    """Cada pedido queda en vuelo hasta `release`; anota cuántos había en vuelo al llegar."""
    in_flight = 0
    seen: list[int] = []

    async def handler(_: httpx.Request) -> httpx.Response:
        nonlocal in_flight
        in_flight += 1
        seen.append(in_flight)
        await release.wait()
        in_flight -= 1
        return chat_response('{"rating": 3, "confidence": 0.5}')

    http = httpx.AsyncClient(base_url="http://ollama", transport=httpx.MockTransport(handler))
    return LlmClient(http, "llama3.2:3b", cache, max_concurrency), seen


async def test_max_concurrency_bounds_requests_in_flight():
    release = asyncio.Event()
    client, seen = blocking_client(release, max_concurrency=2)
    calls = [client.complete(Rating, **{**CALL, "user": f"text {n}"}) for n in range(5)]
    tasks = [asyncio.create_task(call) for call in calls]
    async with asyncio.timeout(1):
        while len(seen) < 2:
            await yield_to_loop(0)
    for _ in range(20):
        await yield_to_loop(0)
    assert seen == [1, 2]
    release.set()
    await asyncio.gather(*tasks)
    assert len(seen) == 5
    assert max(seen) == 2


async def test_cache_hit_does_not_wait_for_a_free_slot():
    cache = FakeCollection()
    warm, _ = make_client([chat_response('{"rating": 5, "confidence": 0.9}')], cache)
    await warm.complete(Rating, **CALL)
    release = asyncio.Event()
    client, seen = blocking_client(release, cache, max_concurrency=1)
    busy = asyncio.create_task(client.complete(Rating, **{**CALL, "user": "other"}))
    async with asyncio.timeout(1):
        while not seen:
            await yield_to_loop(0)
    cached = await asyncio.wait_for(client.complete(Rating, **CALL), timeout=1)
    assert cached == Rating(rating=5, confidence=0.9)
    release.set()
    await busy


async def test_invalid_answers_are_not_cached():
    cache = FakeCollection()
    client, _ = make_client([chat_response('{"rating": 0, "confidence": 1}')] * 3, cache)
    with pytest.raises(LlmInvalidResponseError):
        await client.complete(Rating, **CALL)
    assert cache.docs == {}


async def test_stale_cache_entry_is_replaced():
    cache = FakeCollection()
    key = cache_key("l01", "llama3.2:3b", 1, CALL["system"], CALL["user"])
    cache.docs[key] = {
        "_id": key,
        "task": "l01",
        "model": "llama3.2:3b",
        "prompt_version": 1,
        "response": {"stars": 4},
        "created_at": "2026-11-20T10:00:00Z",
    }
    client, requests = make_client([chat_response('{"rating": 4, "confidence": 0.7}')], cache)
    assert (await client.complete(Rating, **CALL)).rating == 4
    assert len(requests) == 1
    assert cache.docs[key]["response"] == {"rating": 4, "confidence": 0.7}


def test_cache_key_changes_with_every_component():
    base = ("l01", "llama3.2:3b", 1, "system", "user")
    variants = [
        ("translate", *base[1:]),
        (base[0], "qwen2.5:3b", *base[2:]),
        (*base[:2], 2, *base[3:]),
        (*base[:3], "other system", base[4]),
        (*base[:4], "other user"),
    ]
    keys = {cache_key(*args) for args in [base, *variants]}
    assert len(keys) == len(variants) + 1


async def test_api_key_is_sent_as_bearer_token():
    settings = LlmSettings(llm_base_url="https://llm.example", llm_api_key="secret")
    client = LlmClient.from_settings(settings, db=None)
    try:
        assert client._http.headers["Authorization"] == "Bearer secret"
        assert str(client._http.base_url) == "https://llm.example"
    finally:
        await client.aclose()
