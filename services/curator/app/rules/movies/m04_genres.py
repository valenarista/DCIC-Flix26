import re

from app.rules.base import Document, Fix

_SEPARATORS = re.compile(r"[,/|]")


def split_genres(value: object) -> list[str]:
    """El vocabulario del crudo ya es canónico: alcanza con separar y recortar."""
    parts = _SEPARATORS.split(value) if isinstance(value, str) else value
    return [genre.strip() for genre in parts if isinstance(genre, str) and genre.strip()]


def detect(movie: Document) -> bool:
    genres = movie.get("genres")
    return genres is not None and not (
        isinstance(genres, list)
        and all(isinstance(genre, str) and genre and genre == genre.strip() for genre in genres)
    )


def fix(movie: Document) -> Fix:
    return Fix("updated", {"genres": split_genres(movie["genres"])})
