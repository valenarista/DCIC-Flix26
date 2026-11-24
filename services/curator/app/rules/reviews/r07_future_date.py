from datetime import datetime

from app.rules.base import Document, Fix


def detect(review: Document, now: datetime) -> bool:
    date = review.get("date")
    return isinstance(date, datetime) and date > now


def fix(review: Document) -> Fix:
    """No hay de dónde sacar la fecha real: se conserva y queda marcada."""
    return Fix("flagged", evidence={"reason": "future_date"})
