"""Estado del pipeline (PLAN.md §4.2): un único documento `system_state`.

Cada sección tiene un único escritor: `curation` y `catalog` el curator, `recommender`
el recommender. Esa regla es una convención: Mongo no puede imponerla por campo."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict
from pymongo.asynchronous.database import AsyncDatabase

STATE_ID = "pipeline"

StateSection = Literal["curation", "catalog", "recommender"]


class Progress(BaseModel):
    done: int
    total: int


class Curation(BaseModel):
    model_config = ConfigDict(validate_assignment=True)

    status: Literal["pending", "running", "done", "failed"] = "pending"
    rules_version: int | None = None
    run_id: str | None = None
    step: str | None = None
    progress: Progress | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None


class Catalog(BaseModel):
    model_config = ConfigDict(validate_assignment=True)

    active: Literal["raw", "clean"] = "raw"
    version: str | None = None


class RecommenderState(BaseModel):
    model_config = ConfigDict(validate_assignment=True)

    status: Literal["waiting", "training", "ready"] = "waiting"
    model_version: str | None = None
    catalog_version: str | None = None
    trained_at: datetime | None = None


class SystemState(BaseModel):
    curation: Curation = Curation()
    catalog: Catalog = Catalog()
    recommender: RecommenderState = RecommenderState()


_SECTION_MODELS: dict[str, type[BaseModel]] = {
    "curation": Curation,
    "catalog": Catalog,
    "recommender": RecommenderState,
}


async def read_state(db: AsyncDatabase) -> SystemState:
    """Con la colección vacía (cold start) devuelve el estado inicial."""
    document = await db.system_state.find_one({"_id": STATE_ID})
    return SystemState.model_validate(document or {})


async def update_state(db: AsyncDatabase, section: StateSection, **fields: object) -> None:
    """Actualiza solo los campos indicados de una sección, validados contra su modelo."""
    candidate = _SECTION_MODELS[section]()
    for name, value in fields.items():
        if name not in type(candidate).model_fields:
            raise ValueError(f"'{name}' no es un campo de la sección '{section}'")
        setattr(candidate, name, value)
    values = candidate.model_dump(include=set(fields))
    await db.system_state.update_one(
        {"_id": STATE_ID},
        {"$set": {f"{section}.{name}": value for name, value in values.items()}},
        upsert=True,
    )
