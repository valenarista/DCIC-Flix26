"""Contratos de la API del assistant (PLAN.md §5.1 y §8): traducción (`POST /translate`) y
chat cinéfilo en streaming SSE (`POST /chat`). Los comparten `gateway` y `assistant`."""

from typing import Literal

from pydantic import BaseModel, Field, field_validator

from dcicflix_shared.contracts.documents import ObjectIdHex

TargetLang = Literal["es", "pt", "fr", "it", "de"]
ChatRole = Literal["user", "assistant"]
ChatStage = Literal["analyzing", "searching", "generating"]

# El fullplot más largo del dataset ronda los 8.000 caracteres.
MAX_SOURCE_LENGTH = 10_000
MAX_ITEMS = 20

MAX_CHAT_MESSAGE_LENGTH = 1_000
MAX_CHAT_HISTORY = 6
MAX_CHAT_TURN_LENGTH = 2_000
USER_ID_PATTERN = r"^usr_\d{4}$"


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


class ChatTurn(BaseModel):
    role: ChatRole
    content: str = Field(min_length=1, max_length=MAX_CHAT_TURN_LENGTH)

    @field_validator("content")
    @classmethod
    def _strip_content(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("turn content must not be blank")
        return stripped


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=MAX_CHAT_MESSAGE_LENGTH)
    history: list[ChatTurn] = Field(default_factory=list, max_length=MAX_CHAT_HISTORY)
    user_id: str | None = Field(default=None, pattern=USER_ID_PATTERN)

    @field_validator("message")
    @classmethod
    def _strip_message(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("message must not be blank")
        return stripped


class ChatMovie(BaseModel):
    """Metadatos mínimos para pintar una tarjeta clickeable sin reconsultar el catálogo."""

    id: ObjectIdHex
    title: str = Field(min_length=1)
    year: int | None = None
    genres: list[str] = Field(default_factory=list)
    poster: str | None = None
    imdb_rating: float | None = None


class ChatStatusEvent(BaseModel):
    stage: ChatStage


class ChatTokenEvent(BaseModel):
    text: str


class ChatDoneEvent(BaseModel):
    movie_ids: list[ObjectIdHex] = Field(default_factory=list)
    movies: list[ChatMovie] = Field(default_factory=list)


class ChatErrorEvent(BaseModel):
    code: str = Field(min_length=1)
    message: str = Field(min_length=1)


def format_sse(event: str, payload: BaseModel) -> str:
    return f"event: {event}\ndata: {payload.model_dump_json()}\n\n"
