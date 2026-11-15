"""Documentos limpios de MongoDB (PLAN.md §5.3).

BORRADOR: A los ajusta en M1 cuando el diagnóstico defina las anomalías reales.
Los ids son strings hexadecimales (como viajan por la API y los mensajes); si en Mongo
quedan como ObjectId, la conversión es del curator."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class Imdb(BaseModel):
    rating: float | None = None
    votes: int | None = None
    id: int | None = None


class Movie(BaseModel):
    id: str
    title: str
    year: int | None = None
    runtime: int | None = None
    genres: list[str] = []
    directors: list[str] = []
    cast: list[str] = []
    plot: str | None = None
    fullplot: str | None = None
    poster: str | None = None
    released: datetime | None = None
    imdb: Imdb = Imdb()
    merged_from: list[str] = []


class Review(BaseModel):
    id: str
    user_id: str
    movie_id: str
    rating: int | None = Field(default=None, ge=1, le=5)
    rating_source: Literal["original", "llm", "user"]
    text: str
    date: datetime
    source: Literal["seed", "user"]
    interaction_id: str | None = None


class AuditEvent(BaseModel):
    run_id: str
    rule: str
    entity: Literal["movie", "review"]
    entity_id: str
    action: Literal["updated", "deleted", "merged", "imputed", "remapped"]
    before: dict
    after: dict
    evidence: dict | None = None
    ts: datetime
