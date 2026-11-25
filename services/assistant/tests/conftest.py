import json
import os

import httpx
import pytest

from dcicflix_shared.llm import LlmClient

# app.main instancia Settings al importarse: alcanza con un valor de relleno, los tests no
# se conectan a Mongo ni a Ollama.
os.environ.setdefault("MONGO_URI", "mongodb://localhost:27017")


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture(autouse=True)
def no_backoff(monkeypatch):
    async def instant(_delay):
        return None

    monkeypatch.setattr("dcicflix_shared.retry.asyncio.sleep", instant)


class FakeCache:
    """Lo mínimo de AsyncCollection que usa LlmClient para `llm_cache`."""

    def __init__(self) -> None:
        self.docs: dict[str, dict] = {}

    async def find_one(self, query: dict) -> dict | None:
        return self.docs.get(query["_id"])

    async def replace_one(self, query: dict, document: dict, upsert: bool) -> None:
        self.docs[query["_id"]] = document


class FakeOllama:
    """Traduce anteponiendo el idioma que pide el prompt de sistema. Los textos de
    `invalid` reciben una respuesta que no valida; con `down`, no responde."""

    def __init__(self, invalid: set[str] = frozenset(), down: bool = False) -> None:
        self.invalid = invalid
        self.down = down
        self.requests: list[dict] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("connection refused")
        body = json.loads(request.content)
        self.requests.append(body)
        system, user = (message["content"] for message in body["messages"])
        language = system.split(" into ", 1)[1].split(".", 1)[0]
        content = (
            '{"translation": ""}'
            if user in self.invalid
            else json.dumps({"translation": f"[{language}] {user}"})
        )
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    def client(self, cache: FakeCache | None = None) -> LlmClient:
        http = httpx.AsyncClient(
            base_url="http://ollama", transport=httpx.MockTransport(self.handler)
        )
        return LlmClient(http, "llama3.2:3b", cache, max_concurrency=2)
