import asyncio
import json
from collections.abc import AsyncIterator

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pymongo.errors import PyMongoError
from tests.test_chat_retriever import (
    CATALOG,
    ID_DARK_CITY,
    ID_INCEPTION,
    ID_INTERSTELLAR,
    FakeDb,
    _rec_item,
)

from app.chat.pipeline import ChatService
from app.errors import register_error_handlers
from app.main import app
from dcicflix_shared.contracts.assistant import MAX_CHAT_HISTORY
from dcicflix_shared.llm import LlmClient


def _sse_chunk(content: str) -> bytes:
    payload = json.dumps({"choices": [{"index": 0, "delta": {"content": content}}]})
    return f"data: {payload}\n\n".encode()


class _FakeSseStream(httpx.AsyncByteStream):
    def __init__(
        self,
        tokens: list[str],
        *,
        delay_s: float = 0.0,
        fail_after: int | None = None,
    ) -> None:
        self._tokens = tokens
        self._delay_s = delay_s
        self._fail_after = fail_after

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for index, token in enumerate(self._tokens):
            if self._delay_s:
                # conftest.no_backoff parchea asyncio.sleep: call_later espera tiempo real.
                gate = asyncio.Event()
                asyncio.get_running_loop().call_later(self._delay_s, gate.set)
                await gate.wait()
            if self._fail_after is not None and index == self._fail_after:
                raise httpx.ReadError("dropped")
            yield _sse_chunk(token)
        yield b"data: [DONE]\n\n"


def _parse_sse(raw: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    for block in raw.strip().split("\n\n"):
        if not block.strip() or block.strip().startswith(":"):
            continue
        event_name = ""
        data_lines: list[str] = []
        for line in block.splitlines():
            if line.startswith("event:"):
                event_name = line.removeprefix("event:").strip()
            elif line.startswith("data:"):
                data_lines.append(line.removeprefix("data:").strip())
        if event_name and data_lines:
            events.append((event_name, json.loads("\n".join(data_lines))))
    return events


class _FakeChatOllama:
    def __init__(
        self,
        intent_json: str,
        tokens: list[str],
        *,
        down: bool = False,
        reject_status: int | None = None,
        fail_stream_after: int | None = None,
    ) -> None:
        self.intent_json = intent_json
        self.tokens = tokens
        self.down = down
        self.reject_status = reject_status
        self.fail_stream_after = fail_stream_after
        self.requests: list[dict] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("connection refused", request=request)
        if self.reject_status is not None:
            return httpx.Response(self.reject_status, text="model rejected")
        body = json.loads(request.content)
        self.requests.append(body)
        if body.get("stream"):
            return httpx.Response(
                200,
                stream=_FakeSseStream(self.tokens, fail_after=self.fail_stream_after),
            )
        return httpx.Response(200, json={"choices": [{"message": {"content": self.intent_json}}]})

    def client(self) -> LlmClient:
        http = httpx.AsyncClient(
            base_url="http://ollama", transport=httpx.MockTransport(self.handler)
        )
        return LlmClient(http, "llama3.2:3b", cache=None, max_concurrency=2)


def _recommender_client() -> httpx.AsyncClient:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/search":
            return httpx.Response(
                200,
                json={
                    "query": request.url.params["q"],
                    "model_version": "rec-1",
                    "items": [_rec_item(CATALOG[1], 0.94)],
                },
            )
        return httpx.Response(
            200, json={"user_id": "usr_0042", "model_version": "rec-1", "items": []}
        )

    return httpx.AsyncClient(base_url="http://recommender", transport=httpx.MockTransport(handler))


def _client_with(ollama: _FakeChatOllama, *, heartbeat_s: float = 15.0) -> TestClient:
    app.state.chat = ChatService(
        ollama.client(), FakeDb(), _recommender_client(), heartbeat_s=heartbeat_s
    )
    return TestClient(app)


def test_chat_acceptance_scifi_90s_streams_tokens_and_cited_movies():
    intent = json.dumps(
        {
            "intent": "recommend",
            "genres": ["Sci-Fi"],
            "year_from": 1990,
            "year_to": 1999,
            "search_query": "sci-fi twist ending",
            "mentioned_titles": [],
            "people": [],
            "language": "es",
        }
    )
    ollama = _FakeChatOllama(
        intent,
        ["Te recomiendo ", "Dark City (1998), ", "un clásico con giro inesperado.\n", "CITED: 1"],
    )
    prompt = "Recomendame una película de ciencia ficción de los 90 con un giro inesperado"
    response = _client_with(ollama).post("/chat", json={"message": prompt})

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["x-accel-buffering"] == "no"
    events = _parse_sse(response.text)
    stages = [data["stage"] for name, data in events if name == "status"]
    assert stages == ["analyzing", "searching", "generating"]
    text = "".join(data["text"] for name, data in events if name == "token")
    assert text == "Te recomiendo Dark City (1998), un clásico con giro inesperado."
    assert "CITED" not in text
    [done] = [data for name, data in events if name == "done"]
    assert done["movie_ids"] == [ID_DARK_CITY]
    assert done["movies"][0]["title"] == "Dark City"
    assert done["movies"][0]["year"] == 1998


def test_chat_acceptance_compare_inception_and_interstellar():
    intent = json.dumps(
        {
            "intent": "compare",
            "genres": [],
            "year_from": None,
            "year_to": None,
            "search_query": "Inception Interstellar",
            "mentioned_titles": ["Inception", "Interstellar"],
            "people": [],
            "language": "es",
        }
    )
    ollama = _FakeChatOllama(
        intent,
        [
            "Ambas fueron dirigidas por Christopher Nolan ",
            "y exploran la ciencia ficción.\nCITED: 1, 2",
        ],
    )
    response = _client_with(ollama).post(
        "/chat",
        json={
            "message": "¿Qué tienen en común Inception e Interstellar?",
            "history": [
                {"role": "user", "content": "Hola"},
                {"role": "assistant", "content": "¡Hola! ¿Qué querés ver?"},
            ],
        },
    )

    assert response.status_code == 200
    events = _parse_sse(response.text)
    [done] = [data for name, data in events if name == "done"]
    assert done["movie_ids"] == [ID_INCEPTION, ID_INTERSTELLAR]
    assert [movie["title"] for movie in done["movies"]] == ["Inception", "Interstellar"]
    # El prompt de generación incluye historial + contexto con Christopher Nolan.
    gen_messages = ollama.requests[1]["messages"]
    assert "Christopher Nolan" in gen_messages[0]["content"]
    assert len(gen_messages) == 4


def test_chat_other_intent_skips_searching_and_returns_no_movies():
    intent = json.dumps(
        {
            "intent": "other",
            "genres": [],
            "year_from": None,
            "year_to": None,
            "search_query": "",
            "mentioned_titles": [],
            "people": [],
            "language": "es",
        }
    )
    ollama = _FakeChatOllama(intent, ["¡Hola! Puedo recomendarte películas.\nCITED: none"])
    response = _client_with(ollama).post("/chat", json={"message": "Hola!"})

    events = _parse_sse(response.text)
    assert [data["stage"] for name, data in events if name == "status"] == [
        "analyzing",
        "generating",
    ]
    [done] = [data for name, data in events if name == "done"]
    assert done == {"movie_ids": [], "movies": []}


def test_chat_falls_back_when_intent_json_is_invalid():
    ollama = _FakeChatOllama(
        "not valid json",
        ["Podés ver Dark City (1998).\nCITED: 1"],
    )
    response = _client_with(ollama).post(
        "/chat", json={"message": "Película de ciencia ficción de los 90"}
    )

    events = _parse_sse(response.text)
    [done] = [data for name, data in events if name == "done"]
    assert len(done["movie_ids"]) == 1


def test_chat_emits_error_event_when_ollama_is_down():
    ollama = _FakeChatOllama("{}", [], down=True)
    response = _client_with(ollama).post("/chat", json={"message": "Recomendame un drama"})

    assert response.status_code == 200
    events = _parse_sse(response.text)
    assert events[-1][0] == "error"
    assert events[-1][1]["code"] == "LLM_UNAVAILABLE"


def test_chat_emits_error_event_when_ollama_rejects_request():
    ollama = _FakeChatOllama("{}", [], reject_status=404)
    response = _client_with(ollama).post("/chat", json={"message": "Recomendame un drama"})

    events = _parse_sse(response.text)
    assert events[-1][0] == "error"
    assert events[-1][1]["code"] == "LLM_ERROR"


def test_chat_emits_error_event_on_mid_stream_drop():
    intent = json.dumps(
        {
            "intent": "other",
            "genres": [],
            "year_from": None,
            "year_to": None,
            "search_query": "",
            "mentioned_titles": [],
            "people": [],
            "language": "es",
        }
    )
    ollama = _FakeChatOllama(intent, ["Hola ", "mundo"], fail_stream_after=1)
    response = _client_with(ollama).post("/chat", json={"message": "Hola"})

    events = _parse_sse(response.text)
    assert events[-1][0] == "error"
    assert events[-1][1]["code"] == "LLM_UNAVAILABLE"


@pytest.mark.parametrize(
    "body",
    [
        {"message": "   "},
        {"message": "hola", "user_id": "bad"},
        {
            "message": "hola",
            "history": [{"role": "user", "content": "x"}] * (MAX_CHAT_HISTORY + 1),
        },
    ],
    ids=["blank-message", "invalid-user", "history-too-long"],
)
def test_chat_invalid_requests_are_rejected_with_422_before_calling_llm(body):
    ollama = _FakeChatOllama("{}", [])
    response = _client_with(ollama).post("/chat", json=body)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert ollama.requests == []


def test_assistant_returns_standard_json_errors_for_404_and_500():
    response = TestClient(app).get("/no-existe")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"

    broken_app = FastAPI()
    register_error_handlers(broken_app)

    @broken_app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("boom")

    crash = TestClient(broken_app, raise_server_exceptions=False).get("/boom")
    assert crash.status_code == 500
    assert crash.json()["error"]["code"] == "INTERNAL_ERROR"


def test_chat_emits_catalog_unavailable_when_mongo_fails_on_retrieval():
    class BrokenMovies:
        async def distinct(self, _field: str) -> list[str]:
            raise PyMongoError("mongo down")

        def find(self, _query: dict, _projection: dict | None = None):
            raise PyMongoError("mongo down")

    class BrokenDb:
        movies = BrokenMovies()

    intent = json.dumps(
        {
            "intent": "recommend",
            "genres": ["Drama"],
            "year_from": None,
            "year_to": None,
            "search_query": "drama",
            "mentioned_titles": [],
            "people": [],
            "language": "es",
        }
    )
    ollama = _FakeChatOllama(intent, [])
    app.state.chat = ChatService(ollama.client(), BrokenDb(), _recommender_client())
    response = TestClient(app).post("/chat", json={"message": "Recomendame un drama"})

    assert response.status_code == 200
    events = _parse_sse(response.text)
    assert events[-1][0] == "error"
    assert events[-1][1]["code"] == "CATALOG_UNAVAILABLE"


def test_chat_emits_heartbeat_while_waiting_for_slow_llm():
    intent = json.dumps(
        {
            "intent": "other",
            "genres": [],
            "year_from": None,
            "year_to": None,
            "search_query": "",
            "mentioned_titles": [],
            "people": [],
            "language": "es",
        }
    )

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if body.get("stream"):
            return httpx.Response(200, stream=_FakeSseStream(["Hola"], delay_s=0.05))
        return httpx.Response(200, json={"choices": [{"message": {"content": intent}}]})

    http = httpx.AsyncClient(base_url="http://ollama", transport=httpx.MockTransport(handler))
    llm = LlmClient(http, "llama3.2:3b", cache=None, max_concurrency=2)
    app.state.chat = ChatService(llm, FakeDb(), _recommender_client(), heartbeat_s=0.01)
    response = TestClient(app).post("/chat", json={"message": "Hola"})

    assert ": heartbeat\n\n" in response.text
    events = _parse_sse(response.text)
    assert events[-1][0] == "done"
