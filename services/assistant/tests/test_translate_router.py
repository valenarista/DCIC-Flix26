import httpx
import pytest
from fastapi.testclient import TestClient
from tests.conftest import FakeOllama

from app.main import app
from app.translate.translator import Translator
from dcicflix_shared.contracts.assistant import MAX_ITEMS, MAX_SOURCE_LENGTH
from dcicflix_shared.llm import LlmClient

TOO_MANY = [{"key": f"r{n}", "text": "Ok."} for n in range(MAX_ITEMS + 1)]


def client_with(llm: LlmClient) -> TestClient:
    # Sin `with`: el lifespan no corre y no intenta conectarse a Mongo.
    app.state.translator = Translator(llm)
    return TestClient(app)


def test_translate_returns_the_translated_items():
    response = client_with(FakeOllama().client()).post(
        "/translate", json={"items": [{"key": "plot", "text": "A train."}], "target_lang": "es"}
    )
    assert response.status_code == 200
    assert response.json() == {
        "target_lang": "es",
        "items": [{"key": "plot", "text": "[Spanish] A train."}],
    }


def test_unavailable_llm_answers_503_with_the_error_format():
    response = client_with(FakeOllama(down=True).client()).post(
        "/translate", json={"items": [{"key": "plot", "text": "A train."}], "target_lang": "es"}
    )
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "LLM_UNAVAILABLE"


def test_rejected_request_answers_502():
    def not_found(_: httpx.Request) -> httpx.Response:
        return httpx.Response(404, text="model not found")

    http = httpx.AsyncClient(base_url="http://ollama", transport=httpx.MockTransport(not_found))
    response = client_with(LlmClient(http, "missing", None)).post(
        "/translate", json={"items": [{"key": "plot", "text": "A train."}], "target_lang": "es"}
    )
    assert response.status_code == 502
    assert response.json()["error"]["code"] == "LLM_ERROR"


@pytest.mark.parametrize(
    "body",
    [
        {"items": [{"key": "plot", "text": "A train."}], "target_lang": "en"},
        {"items": [{"key": "plot", "text": ""}], "target_lang": "es"},
        {"items": [{"key": "plot", "text": "x" * (MAX_SOURCE_LENGTH + 1)}], "target_lang": "es"},
        {"items": TOO_MANY, "target_lang": "es"},
    ],
    ids=["unknown-language", "empty-text", "text-too-long", "too-many-items"],
)
def test_invalid_requests_are_rejected_before_calling_the_llm(body):
    ollama = FakeOllama()
    response = client_with(ollama.client()).post("/translate", json=body)
    assert response.status_code == 422
    assert ollama.requests == []
