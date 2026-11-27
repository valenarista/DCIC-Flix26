import pytest
from tests.conftest import FakeCache, FakeOllama

from app.translate.translator import (
    EXAMPLE_TRANSLATIONS,
    LANGUAGES,
    Translator,
    system_prompt,
)
from dcicflix_shared.contracts.assistant import TranslateItem
from dcicflix_shared.llm import LlmUnavailableError

pytestmark = pytest.mark.anyio

PLOT = "A group of bandits stage a brazen train hold-up."


def item(key: str, text: str) -> TranslateItem:
    return TranslateItem(key=key, text=text)


def test_prompt_names_the_language_and_keeps_proper_names():
    prompt = system_prompt("pt")
    assert "into Portuguese." in prompt
    assert "even when an official Portuguese title exists" in prompt
    assert "Names of people, characters and places" in prompt


@pytest.mark.parametrize("target_lang", list(LANGUAGES))
def test_every_language_has_an_example_that_keeps_the_title(target_lang):
    prompt = system_prompt(target_lang)
    assert EXAMPLE_TRANSLATIONS[target_lang] in prompt
    assert EXAMPLE_TRANSLATIONS[target_lang].startswith("Singin' in the Rain ")


async def test_items_come_back_translated_with_their_keys_in_order():
    ollama = FakeOllama()
    translator = Translator(ollama.client())
    result = await translator.translate([item("plot", PLOT), item("r1", "Loved it.")], "es")
    assert result == [item("plot", f"[Spanish] {PLOT}"), item("r1", "[Spanish] Loved it.")]


async def test_translation_is_requested_as_plain_text_not_json():
    ollama = FakeOllama()
    await Translator(ollama.client()).translate([item("plot", PLOT)], "pt")
    [request] = ollama.requests
    assert "response_format" not in request
    assert "JSON" not in request["messages"][0]["content"]


async def test_repeated_texts_share_one_inference():
    ollama = FakeOllama()
    translator = Translator(ollama.client())
    result = await translator.translate([item("r1", "Boring."), item("r2", "Boring.")], "fr")
    assert [i.key for i in result] == ["r1", "r2"]
    assert len(ollama.requests) == 1


async def test_second_request_is_served_from_the_cache_per_language():
    ollama = FakeOllama()
    translator = Translator(ollama.client(FakeCache()))
    await translator.translate([item("plot", PLOT)], "es")
    await translator.translate([item("plot", PLOT)], "de")
    again = await translator.translate([item("plot", PLOT)], "es")
    assert again == [item("plot", f"[Spanish] {PLOT}")]
    assert len(ollama.requests) == 2


async def test_text_without_a_valid_answer_is_left_out():
    ollama = FakeOllama(invalid={"???"})
    translator = Translator(ollama.client())
    result = await translator.translate([item("r1", "???"), item("r2", "Great.")], "it")
    assert result == [item("r2", "[Italian] Great.")]


async def test_unavailable_provider_propagates():
    translator = Translator(FakeOllama(down=True).client())
    with pytest.raises(LlmUnavailableError):
        await translator.translate([item("plot", PLOT), item("r1", "Great.")], "es")
