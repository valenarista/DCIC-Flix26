"""Remapeo de `movie_id` (R02). Va antes de buscar huérfanas: si no, se borrarían reseñas
válidas que apuntaban a una copia duplicada (PLAN.md §6.1, paso 4)."""

import re

from bson import ObjectId

from app.rules.base import Document, Fix

_HEX_ID = re.compile(r"[0-9a-fA-F]{24}")


def resolve(movie_id: object, canonical: dict[ObjectId, ObjectId]) -> ObjectId | None:
    """Id canónico de la película a la que apunta la reseña, o None si no existe."""
    if isinstance(movie_id, str) and _HEX_ID.fullmatch(movie_id.strip()):
        movie_id = ObjectId(movie_id.strip())
    return canonical.get(movie_id) if isinstance(movie_id, ObjectId) else None


def detect(review: Document, canonical: dict[ObjectId, ObjectId]) -> bool:
    resolved = resolve(review.get("movie_id"), canonical)
    return resolved is not None and resolved != review["movie_id"]


def fix(review: Document, canonical: dict[ObjectId, ObjectId]) -> Fix:
    return Fix("remapped", {"movie_id": resolve(review["movie_id"], canonical)})
