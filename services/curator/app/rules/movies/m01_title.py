import unicodedata

from app.rules.base import Document, Fix


def normalize_title(title: str) -> str:
    return " ".join(unicodedata.normalize("NFC", title).split())


def detect(movie: Document) -> bool:
    title = movie.get("title")
    return not isinstance(title, str) or title != normalize_title(title)


def fix(movie: Document) -> Fix:
    return Fix("updated", {"title": normalize_title(movie["title"])})
