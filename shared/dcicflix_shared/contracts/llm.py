"""Documentos de `llm_cache` (PLAN.md §5.3). Los escriben y leen curator y assistant a
través de `dcicflix_shared.llm`."""

from datetime import datetime
from typing import Annotated, Any

from pydantic import AliasChoices, BaseModel, Field

CacheKey = Annotated[
    str, Field(pattern=r"^[0-9a-f]{64}$", validation_alias=AliasChoices("_id", "id"))
]


class LlmCacheEntry(BaseModel):
    id: CacheKey
    task: str = Field(min_length=1)
    model: str = Field(min_length=1)
    prompt_version: int = Field(ge=1)
    response: dict[str, Any]
    created_at: datetime
