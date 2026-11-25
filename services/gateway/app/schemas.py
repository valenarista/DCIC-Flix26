"""Esquemas de la API pública (PLAN.md §5.1). El OpenAPI generado a partir de acá es el
contrato con el frontend. Los de auditoría son borrador: A los ajusta en M2."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from dcicflix_shared.contracts.documents import Review


class Page[T](BaseModel):
    items: list[T]
    page: int
    size: int
    total: int


class MovieSummary(BaseModel):
    id: str
    title: str
    year: int | None
    genres: list[str]
    poster: str | None
    imdb_rating: float | None


class ReviewItem(Review):
    """El crudo trae fechas que ni el curator logra interpretar ("yesterday" sin `_id`
    útil, texto libre): se muestra la reseña sin fecha en lugar de ocultarla."""

    date: datetime | None


class UserSummary(BaseModel):
    user_id: str
    user_name: str
    review_count: int


class InteractionRequest(BaseModel):
    user_id: str = Field(pattern=r"^usr_\d{4}$")
    movie_id: str = Field(pattern=r"^[0-9a-f]{24}$")
    rating: int = Field(ge=1, le=5)
    text: str = Field(min_length=10, max_length=2000)


class InteractionAccepted(BaseModel):
    interaction_id: str


class InteractionStatus(BaseModel):
    interaction_id: str
    status: Literal["pending", "persisted", "rejected"]
    reason: str | None = None


class Recommendation(BaseModel):
    movie: MovieSummary
    score: float
    explanation: str | None = None


class RecommendationList(BaseModel):
    """`fallback` indica populares genéricos: usuario sin historial o recommender caído."""

    items: list[Recommendation]
    fallback: bool
    model_version: str | None = None


class RuleCount(BaseModel):
    rule: str
    description: str
    detected: int
    fixed: int


class LlmCalibration(BaseModel):
    imputed: int
    stars_distribution: dict[str, int]
    exact_accuracy: float
    within_one_accuracy: float
    mae: float
    confusion_matrix: list[list[int]]


class AuditSummary(BaseModel):
    run_id: str
    rules_version: int
    llm_model: str
    duration_seconds: float
    rules: list[RuleCount]
    postconditions: dict[str, int]
    llm: LlmCalibration


class TranslateItem(BaseModel):
    key: str
    text: str


class TranslateRequest(BaseModel):
    items: list[TranslateItem]
    target_lang: Literal["es", "pt", "fr", "it", "de"]


class TranslateResponse(BaseModel):
    target_lang: str
    items: list[TranslateItem]


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class ChatRequest(BaseModel):
    message: str
    history: list[ChatTurn] = Field(default=[], max_length=6)
    user_id: str | None = None
