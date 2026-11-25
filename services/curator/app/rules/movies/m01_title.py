from app.rules.base import Document, Fix
from dcicflix_shared.normalize import normalize_title


def detect(movie: Document) -> bool:
    title = movie.get("title")
    return not isinstance(title, str) or title != normalize_title(title)


def fix(movie: Document) -> Fix:
    return Fix("updated", {"title": normalize_title(movie["title"])})
