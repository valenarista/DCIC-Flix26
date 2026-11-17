"""Contratos de la API interna del recommender (PLAN.md §5.1)."""

from datetime import datetime

from pydantic import BaseModel, Field


class RecommendedItem(BaseModel):
    """Trae lo necesario para pintar la tarjeta: el gateway no consulta Mongo por ítem."""

    movie_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    year: int | None = None
    poster: str | None = None
    genres: list[str] = []
    imdb_rating: float | None = None
    score: float
    reason: str | None = None


class UserRecommendationsResponse(BaseModel):
    user_id: str = Field(min_length=1)
    model_version: str = Field(min_length=1)
    fallback: bool = False
    items: list[RecommendedItem]


class SimilarMoviesResponse(BaseModel):
    movie_id: str = Field(min_length=1)
    model_version: str = Field(min_length=1)
    items: list[RecommendedItem]


class SearchResponse(BaseModel):
    query: str
    model_version: str = Field(min_length=1)
    items: list[RecommendedItem]


class ModelInfoResponse(BaseModel):
    model_version: str = Field(min_length=1)
    catalog_version: str = Field(min_length=1)
    trained_at: datetime
    components: list[str] = []
    catalog_size: int = Field(ge=0)
    user_count: int = Field(default=0, ge=0)
    metrics: dict[str, float] = {}
