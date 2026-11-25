from app.rules.base import Document, Fix
from dcicflix_shared.normalize import split_genres


def detect(movie: Document) -> bool:
    genres = movie.get("genres")
    return genres is not None and not (
        isinstance(genres, list)
        and all(isinstance(genre, str) and genre and genre == genre.strip() for genre in genres)
    )


def fix(movie: Document) -> Fix:
    return Fix("updated", {"genres": split_genres(movie["genres"])})
