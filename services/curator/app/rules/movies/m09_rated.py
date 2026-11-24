from app.rules.base import Document, Fix


def detect(movie: Document) -> bool:
    rated = movie.get("rated")
    return isinstance(rated, str) and rated != rated.strip().upper()


def fix(movie: Document) -> Fix:
    return Fix("updated", {"rated": movie["rated"].strip().upper()})
