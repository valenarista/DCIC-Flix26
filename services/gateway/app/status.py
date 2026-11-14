"""Traducción de `system_state` a fase visible y feature flags (PLAN.md §4.3).

El frontend solo lee estos flags: no conoce la lógica de fases. DEGRADED llega con el
sondeo del recommender (M1); hoy no hay forma de producirlo."""

from enum import StrEnum

from pydantic import BaseModel

from dcicflix_shared.state import SystemState


class Phase(StrEnum):
    CURATING = "CURATING"
    INDEXING = "INDEXING"
    READY = "READY"


class Features(BaseModel):
    browse: bool
    recommendations: bool
    interactions: bool
    translation: bool
    chat: bool


class CurationStatus(BaseModel):
    status: str
    step: str | None
    progress: float | None


class RecommenderStatus(BaseModel):
    status: str


class StatusResponse(BaseModel):
    phase: Phase
    message: str
    curation: CurationStatus
    recommender: RecommenderStatus
    features: Features


FEATURES_BY_PHASE = {
    Phase.CURATING: Features(
        browse=True, recommendations=False, interactions=False, translation=False, chat=False
    ),
    Phase.INDEXING: Features(
        browse=True, recommendations=False, interactions=False, translation=True, chat=False
    ),
    Phase.READY: Features(
        browse=True, recommendations=True, interactions=True, translation=True, chat=True
    ),
}


def derive_phase(state: SystemState) -> Phase:
    if state.curation.status != "done":
        return Phase.CURATING
    recommender = state.recommender
    if recommender.status == "ready" and recommender.catalog_version == state.catalog.version:
        return Phase.READY
    return Phase.INDEXING


def build_message(phase: Phase, state: SystemState) -> str:
    if phase is Phase.READY:
        return "Sistema listo"
    if phase is Phase.INDEXING:
        return "Entrenando el motor de recomendaciones"
    progress = state.curation.progress
    if progress and progress.total:
        return f"Curando el catálogo ({progress.done}/{progress.total})"
    return "Curando el catálogo"


def build_status(state: SystemState) -> StatusResponse:
    phase = derive_phase(state)
    progress = state.curation.progress
    return StatusResponse(
        phase=phase,
        message=build_message(phase, state),
        curation=CurationStatus(
            status=state.curation.status,
            step=state.curation.step,
            progress=progress.done / progress.total if progress and progress.total else None,
        ),
        recommender=RecommenderStatus(status=state.recommender.status),
        features=FEATURES_BY_PHASE[phase],
    )
