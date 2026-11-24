"""Votos duplicados (R05). Corre después del remapeo de R02: dos votos del mismo usuario a
dos copias de la misma película recién chocan ahí (PLAN.md §6.1, paso 7)."""

from collections.abc import Sequence
from datetime import UTC, datetime

from bson import ObjectId

from app.rules.base import Document, Fix
from app.rules.reviews.r02_movie_id import resolve
from app.rules.reviews.r04_junk_comment import is_junk_comment

_NO_DATE = datetime.min.replace(tzinfo=UTC)


def vote_key(review: Document, canonical: dict[ObjectId, ObjectId]) -> tuple:
    """Usuario y película canónica: sirve igual sobre el crudo y sobre lo ya remapeado."""
    return review["user_id"], resolve(review["movie_id"], canonical)


def _preference(review: Document) -> tuple:
    comment = review.get("comment")
    has_text = isinstance(comment, str) and not is_junk_comment(comment)
    date = review.get("date")
    return (
        has_text,
        date if isinstance(date, datetime) else _NO_DATE,
        len(comment) if has_text else 0,
        review["_id"],
    )


def pick_kept(votes: Sequence[Document]) -> Document:
    """El voto que se conserva: con texto válido, después el más reciente, después el de
    texto más largo. El `_id` solo desempata para que el resultado no dependa del orden."""
    return max(votes, key=_preference)


def fix(review: Document, kept: Document) -> Fix:
    return Fix("deleted", evidence={"kept": kept["_id"]})
