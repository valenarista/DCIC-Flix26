from app.rules.base import Document, Fix
from dcicflix_shared.normalize import is_int, parse_votes


def detect(movie: Document) -> bool:
    votes = (movie.get("imdb") or {}).get("votes")
    return votes is not None and not (is_int(votes) and votes >= 0)


def fix(movie: Document) -> Fix:
    imdb = movie["imdb"]
    return Fix("updated", {"imdb": {**imdb, "votes": parse_votes(imdb["votes"])}})
