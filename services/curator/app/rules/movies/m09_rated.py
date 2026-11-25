from app.rules.base import Document, Fix
from dcicflix_shared.normalize import normalize_rated


def detect(movie: Document) -> bool:
    rated = movie.get("rated")
    return isinstance(rated, str) and rated != rated.strip().upper()


def fix(movie: Document) -> Fix:
    return Fix("updated", {"rated": normalize_rated(movie["rated"])})
