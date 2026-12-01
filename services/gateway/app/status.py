"""Traducción de `system_state` a fase visible y feature flags (PLAN.md §4.3).

El frontend solo lee estos flags: no conoce la lógica de fases."""

from enum import StrEnum

from pydantic import BaseModel

from dcicflix_shared.state import SystemState


class Phase(StrEnum):
    CURATING = "CURATING"
    INDEXING = "INDEXING"
    READY = "READY"
    DEGRADED = "DEGRADED"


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
    # Sin recomendador el gateway responde con populares y los votos siguen yendo a la cola.
    Phase.DEGRADED: Features(
        browse=True, recommendations=True, interactions=True, translation=True, chat=True
    ),
}


def derive_phase(state: SystemState, recommender_alive: bool | None = True) -> Phase:
    """`recommender_alive=None` es "todavía no respondió desde que arrancó el gateway": en un
    warm start el modelo se está cargando, no está caído."""
    if state.curation.status != "done":
        return Phase.CURATING
    recommender = state.recommender
    if recommender.status == "ready" and recommender.catalog_version == state.catalog.version:
        # El flag `ready` puede ser de una corrida anterior: manda lo que responde ahora.
        if recommender_alive is None:
            return Phase.INDEXING
        return Phase.READY if recommender_alive else Phase.DEGRADED
    return Phase.INDEXING


def build_message(phase: Phase, state: SystemState) -> str:
    if phase is Phase.READY:
        return "Sistema listo"
    if phase is Phase.DEGRADED:
        return "El recomendador no responde: se muestran las películas más populares"
    if phase is Phase.INDEXING:
        recommender = state.recommender
        if recommender.status == "ready" and recommender.catalog_version == state.catalog.version:
            return "Cargando el motor de recomendaciones"
        return "Entrenando el motor de recomendaciones"
    if state.curation.status == "failed":
        # El curator se relanza solo (`restart: on-failure`) y retoma desde la caché del LLM:
        # con el progreso viejo, el banner parecía avanzar mientras Ollama estaba caído.
        return "La curación se interrumpió y se reanuda sola en unos segundos"
    progress = state.curation.progress
    if progress and progress.total:
        return f"Curando el catálogo ({progress.done}/{progress.total})"
    return "Curando el catálogo"


def build_status(state: SystemState, recommender_alive: bool | None = True) -> StatusResponse:
    phase = derive_phase(state, recommender_alive)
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
