from app.rules.base import Document, Fix, is_int


def parse_votes(value: object) -> int | None:
    if is_int(value):
        return value if value >= 0 else None
    digits = value.replace(",", "").strip() if isinstance(value, str) else ""
    return int(digits) if digits.isdigit() else None


def detect(movie: Document) -> bool:
    votes = (movie.get("imdb") or {}).get("votes")
    return votes is not None and not (is_int(votes) and votes >= 0)


def fix(movie: Document) -> Fix:
    imdb = movie["imdb"]
    return Fix("updated", {"imdb": {**imdb, "votes": parse_votes(imdb["votes"])}})
