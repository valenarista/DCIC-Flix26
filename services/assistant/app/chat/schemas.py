"""Modelos internos del pipeline RAG del chat cinéfilo (PLAN.md §8)."""

from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict

from dcicflix_shared.contracts.assistant import ChatMovie

IntentKind = Literal["recommend", "compare", "info", "similar", "other"]


class ChatIntent(BaseModel):
    """Salida estructurada de la etapa 1. Sin restricciones `ge`/`le` en el esquema JSON
    para que un modelo de 3B no desperdicie reintentos por un 0: se sanea después."""

    model_config = ConfigDict(extra="forbid")

    intent: IntentKind
    genres: list[str]
    year_from: int | None
    year_to: int | None
    search_query: str
    mentioned_titles: list[str]
    people: list[str]
    language: str


@dataclass(slots=True)
class CandidateMovie:
    id: str
    title: str
    year: int | None
    genres: list[str]
    directors: list[str]
    writers: list[str]
    cast: list[str]
    plot: str | None
    fullplot: str | None
    poster: str | None
    runtime: int | None
    imdb_rating: float | None
    imdb_votes: int | None
    awards_text: str | None
    reason: str | None = None
    pinned: bool = False
    related: bool = False

    def to_chat_movie(self) -> ChatMovie:
        return ChatMovie(
            id=self.id,
            title=self.title,
            year=self.year,
            genres=list(self.genres),
            poster=self.poster,
            imdb_rating=self.imdb_rating,
        )


@dataclass(slots=True)
class RetrievalResult:
    candidates: list[CandidateMovie]
    missing_titles: list[str]
    degraded: bool = False
