from app.rules.base import Document, Fix
from dcicflix_shared.normalize import is_number, parse_imdb_rating


def detect(movie: Document) -> bool:
    rating = (movie.get("imdb") or {}).get("rating")
    return rating is not None and not (is_number(rating) and 0 <= rating <= 10)


def fix(movie: Document) -> Fix:
    imdb = movie["imdb"]
    return Fix("updated", {"imdb": {**imdb, "rating": parse_imdb_rating(imdb["rating"])}})
