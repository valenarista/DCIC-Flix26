"""Documentos limpios de MongoDB (PLAN.md §5.3).

Los escribe el curator y los leen gateway, recommender y assistant. Los ids se guardan
como strings hexadecimales también en Mongo, así el documento y el contrato coinciden
sin conversiones; al leer, `_id` se acepta como alias de `id`. Los rangos son los que
la validación final del curator exige como postcondición (PLAN.md §6.1, paso 9)."""

from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import AliasChoices, BaseModel, Field, model_validator

YEAR_MIN = 1880
YEAR_MAX = 2026

ObjectIdHex = Annotated[str, Field(pattern=r"^[0-9a-f]{24}$")]
DocumentId = Annotated[ObjectIdHex, Field(validation_alias=AliasChoices("_id", "id"))]
RuleId = Annotated[str, Field(pattern=r"^([MRL]\d{2}|UNCLASSIFIED)$")]


class Imdb(BaseModel):
    rating: float | None = Field(default=None, ge=0, le=10)
    votes: int | None = Field(default=None, ge=0)
    id: int | None = None


class Awards(BaseModel):
    wins: int = Field(default=0, ge=0)
    nominations: int = Field(default=0, ge=0)
    text: str | None = None


class Movie(BaseModel):
    id: DocumentId
    title: str = Field(min_length=1)
    year: int | None = Field(default=None, ge=YEAR_MIN, le=YEAR_MAX)
    runtime: int | None = Field(default=None, gt=0)
    genres: list[str] = []
    directors: list[str] = []
    writers: list[str] = []
    cast: list[str] = []
    countries: list[str] = []
    languages: list[str] = []
    rated: str | None = None
    plot: str | None = None
    fullplot: str | None = None
    poster: str | None = None
    released: datetime | None = None
    imdb: Imdb = Imdb()
    awards: Awards = Awards()
    merged_from: list[ObjectIdHex] = []


class Review(BaseModel):
    id: DocumentId
    user_id: str
    user_name: str
    movie_id: ObjectIdHex
    rating: int | None = Field(default=None, ge=1, le=5)
    rating_source: Literal["original", "llm", "user"] | None
    text: str | None = None
    date: datetime
    source: Literal["seed", "user"]
    interaction_id: str | None = None

    @model_validator(mode="after")
    def check_rating_and_text(self) -> Self:
        """Sin rating solo sobrevive una reseña que L01 no pudo resolver, y por eso tiene
        texto. Un voto con comentario basura conserva el rating sin texto (D4)."""
        if (self.rating is None) != (self.rating_source is None):
            raise ValueError("rating and rating_source must be both set or both null")
        if self.rating is None and self.text is None:
            raise ValueError("a review needs a rating or a text")
        return self


AuditAction = Literal["updated", "deleted", "merged", "imputed", "remapped", "flagged"]


class AuditEvent(BaseModel):
    run_id: str
    rule: RuleId
    entity: Literal["movie", "review"]
    entity_id: ObjectIdHex
    # flagged: detectado pero no corregido (fecha ambigua, UNCLASSIFIED, L01 sin resolver).
    action: AuditAction
    before: dict
    after: dict
    evidence: dict | None = None
    ts: datetime


class LlmEvidence(BaseModel):
    """`evidence` de un evento L01. Las reseñas con el mismo texto normalizado comparten
    una sola inferencia: `text_hash` identifica el grupo y `representative` es la reseña
    cuyo texto se le mandó al modelo."""

    model: str
    prompt_version: int = Field(ge=1)
    confidence: float | None = Field(default=None, ge=0, le=1)
    rationale: str | None = None
    text_hash: str
    group_size: int = Field(ge=1)
    representative: ObjectIdHex
    reason: Literal["invalid_response", "skipped"] | None = None


StarCounts = Annotated[list[int], Field(min_length=5, max_length=5)]


class RatingMetrics(BaseModel):
    """Exactitud de ratings inferidos contra ratings conocidos. `confusion[i][j]` cuenta
    los de i+1 estrellas que el modelo leyó como j+1; las no resueltas cuentan como error
    en `exact` y `within_1` y quedan fuera de `mae` y de la matriz."""

    n: int
    exact: float | None
    within_1: float | None
    mae: float | None
    unresolved: int
    confusion: Annotated[list[StarCounts], Field(min_length=5, max_length=5)]


class Imputation(BaseModel):
    """Resumen de L01 en `audit_runs`. `template_agreement` compara cada texto imputado
    con el rating único que ese mismo texto tiene en reseñas calificadas, cuando existe.
    El prompt queda guardado para que la calibración use exactamente el mismo."""

    model: str
    prompt_version: int
    system_prompt: str
    few_shot_ids: list[ObjectIdHex]
    reviews: int
    texts: int
    imputed: int
    unresolved: int
    stars: StarCounts
    template_agreement: RatingMetrics | None = None


class Calibration(BaseModel):
    """Muestra estratificada de reseñas con rating conocido, ocultado al modelo (§6.3)."""

    model: str
    prompt_version: int
    per_star: int
    metrics: RatingMetrics


class Postconditions(BaseModel):
    """El "después" de la validación final (PLAN.md §6.1, paso 9). `detectors` vuelve a
    correr los detectores del diagnóstico: solo las reglas que marcan sin corregir pueden
    quedar por encima de 0."""

    detectors: dict[RuleId, int]
    movies: int
    reviews: int
    unclassified: int
    orphan_reviews: int
    duplicate_votes: int


class AuditRun(BaseModel):
    """Una corrida del curator. `diagnosis` es el "antes" y `postconditions` el "después";
    `corrections` cuenta los `audit_events` por regla y acción."""

    run_id: str
    rules_version: int
    status: Literal["running", "done", "failed"]
    started_at: datetime
    finished_at: datetime | None = None
    durations: dict[str, float] = {}
    diagnosis: dict[RuleId, int] = {}
    corrections: dict[RuleId, dict[AuditAction, int]] = {}
    postconditions: Postconditions | None = None
    imputation: Imputation | None = None
    calibration: Calibration | None = None
    error: str | None = None
