"""Imputación de ratings con el LLM (L01). La parte pura: qué reseñas entran, cómo se
agrupan por texto y qué cambia en cada una. La llamada al modelo está en `app.imputation`."""

import hashlib

from app.rules.base import Document, Fix


def detect(review: Document) -> bool:
    """Corre al final del pipeline: una reseña sin rating y sin texto ya la borró R04."""
    return review.get("rating") is None and isinstance(review.get("comment"), str)


def normalize_text(text: str) -> str:
    return " ".join(text.split()).casefold()


def text_hash(text: str) -> str:
    return hashlib.sha256(normalize_text(text).encode()).hexdigest()[:16]


def fix(rating: int, evidence: dict) -> Fix:
    return Fix("imputed", {"rating": rating, "rating_source": "llm"}, evidence)


def flag(evidence: dict) -> Fix:
    return Fix("flagged", evidence=evidence)
