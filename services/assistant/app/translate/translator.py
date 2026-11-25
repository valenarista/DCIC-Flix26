"""Traducción de sinopsis y reseñas con el LLM (PLAN.md §8).

Se infiere una vez por texto distinto y cada respuesta queda en `llm_cache`, con el idioma
dentro del prompt de sistema: la segunda vez que alguien pide la misma traducción no llega
a Ollama. La concurrencia contra el proveedor la acota el `LlmClient` del servicio."""

import asyncio
import logging
from collections.abc import Sequence

from pydantic import BaseModel, ConfigDict, Field

from dcicflix_shared.contracts.assistant import TargetLang, TranslateItem
from dcicflix_shared.llm import LlmClient, LlmInvalidResponseError

TASK = "translate"
# Subirla cuando cambie el prompt: entra en la clave de la caché.
PROMPT_VERSION = 2

LANGUAGES: dict[TargetLang, str] = {
    "es": "Spanish",
    "pt": "Portuguese",
    "fr": "French",
    "it": "Italian",
    "de": "German",
}

# Los títulos quedan en el idioma original aunque exista uno oficial traducido: la ficha
# muestra el título del catálogo, y un modelo de 3B no conoce los oficiales de forma
# confiable (sin el ejemplo devolvía "El Padrino" en español y "Der Godfather" en alemán).
EXAMPLE_SOURCE = (
    "Singin' in the Rain is pure joy: Gene Kelly dancing through the streets of Hollywood "
    "is unforgettable."
)
EXAMPLE_TRANSLATIONS: dict[TargetLang, str] = {
    "es": "Singin' in the Rain es pura alegría: Gene Kelly bailando por las calles de "
    "Hollywood es inolvidable.",
    "pt": "Singin' in the Rain é pura alegria: Gene Kelly dançando pelas ruas de Hollywood "
    "é inesquecível.",
    "fr": "Singin' in the Rain est un pur bonheur : Gene Kelly dansant dans les rues de "
    "Hollywood est inoubliable.",
    "it": "Singin' in the Rain è pura gioia: Gene Kelly che balla per le strade di Hollywood "
    "è indimenticabile.",
    "de": "Singin' in the Rain ist pure Freude: Gene Kelly, der durch die Straßen von "
    "Hollywood tanzt, ist unvergesslich.",
}

SYSTEM_PROMPT = """You translate movie plots and user reviews into {language}.
Movie titles stay exactly as written in the source, in their original language, even when \
an official {language} title exists. Never translate a title, not even partially.
Names of people, characters and places also stay exactly as written.
Keep the meaning, the tone and the paragraph breaks. Do not add notes or explanations.
Answer only with JSON: "translation" (the translated text).

Example:
Text: "{example_source}"
Translation: "{example_translation}\""""

logger = logging.getLogger(__name__)


class Translation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    translation: str = Field(min_length=1)


def system_prompt(target_lang: TargetLang) -> str:
    return SYSTEM_PROMPT.format(
        language=LANGUAGES[target_lang],
        example_source=EXAMPLE_SOURCE,
        example_translation=EXAMPLE_TRANSLATIONS[target_lang],
    )


class Translator:
    def __init__(self, llm: LlmClient) -> None:
        self._llm = llm

    async def translate(
        self, items: Sequence[TranslateItem], target_lang: TargetLang
    ) -> list[TranslateItem]:
        """Los ítems cuya respuesta no validó se omiten. Si el proveedor no responde, se
        propaga el error: no hay traducción parcial que valga la pena devolver."""
        system = system_prompt(target_lang)
        texts = list(dict.fromkeys(item.text for item in items))
        translated: dict[str, str | None] = {}

        async def translate_one(text: str) -> None:
            try:
                result = await self._llm.complete(
                    Translation,
                    task=TASK,
                    prompt_version=PROMPT_VERSION,
                    system=system,
                    user=text,
                )
                translated[text] = result.translation
            except LlmInvalidResponseError:
                logger.warning("no valid translation to %s for a text", target_lang)
                translated[text] = None

        try:
            async with asyncio.TaskGroup() as group:
                for text in texts:
                    group.create_task(translate_one(text))
        except ExceptionGroup as failure:
            # Si Ollama se cae fallan todos los pedidos en vuelo por la misma causa.
            raise failure.exceptions[0] from None

        return [
            TranslateItem(key=item.key, text=text)
            for item in items
            if (text := translated[item.text]) is not None
        ]
