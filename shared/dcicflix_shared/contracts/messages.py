"""Mensajes de RabbitMQ (PLAN.md §5.2): sobre común y un payload por tipo."""

from datetime import datetime
from typing import ClassVar, Literal
from uuid import UUID

from pydantic import BaseModel, Field


class Envelope[P: BaseModel](BaseModel):
    """Igual para comandos y eventos. `type` coincide con la routing key."""

    message_id: UUID
    type: str
    schema_version: int = 1
    occurred_at: datetime
    producer: str
    correlation_id: str | None = None
    payload: P


class InteractionSubmit(BaseModel):
    TYPE: ClassVar[str] = "interaction.submit"

    interaction_id: UUID
    user_id: str
    movie_id: str
    rating: int = Field(ge=1, le=5)
    text: str = Field(min_length=10, max_length=2000)


class InteractionPersisted(BaseModel):
    TYPE: ClassVar[str] = "interaction.persisted"

    interaction_id: UUID
    user_id: str
    movie_id: str
    rating: int = Field(ge=1, le=5)
    op: Literal["created", "updated"]


class CurationProgress(BaseModel):
    TYPE: ClassVar[str] = "curation.progress"

    run_id: str
    step: str
    done: int
    total: int


class CatalogCleaned(BaseModel):
    TYPE: ClassVar[str] = "catalog.cleaned"

    run_id: str
    catalog_version: str
    counts: dict[str, int]


class RecommenderReady(BaseModel):
    TYPE: ClassVar[str] = "recommender.ready"

    model_version: str
    catalog_version: str
    trained_at: datetime
    metrics: dict[str, float]
