"""Contratos de la API de traducción (PLAN.md §5.1 y §8): los usan el gateway, que expone
`POST /api/translate`, y el assistant, que la resuelve en `POST /translate`."""

from typing import Literal

from pydantic import BaseModel, Field

TargetLang = Literal["es", "pt", "fr", "it", "de"]

# El fullplot más largo del dataset ronda los 8.000 caracteres.
MAX_SOURCE_LENGTH = 10_000
MAX_ITEMS = 20


class TranslateItem(BaseModel):
    """`key` la elige quien pide (`plot`, `fullplot`, el id de la reseña) y vuelve igual."""

    key: str = Field(min_length=1)
    text: str = Field(min_length=1)


class SourceItem(TranslateItem):
    # El límite va solo en el pedido: una traducción puede salir más larga que el original.
    text: str = Field(min_length=1, max_length=MAX_SOURCE_LENGTH)


class TranslateRequest(BaseModel):
    items: list[SourceItem] = Field(max_length=MAX_ITEMS)
    target_lang: TargetLang


class TranslateResponse(BaseModel):
    """Un ítem que el modelo no pudo traducir no aparece en `items`: se muestra el original."""

    target_lang: TargetLang
    items: list[TranslateItem]
