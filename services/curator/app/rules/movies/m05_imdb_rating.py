from app.rules.base import Document, Fix, is_number


def parse_imdb_rating(value: object) -> float | None:
    if isinstance(value, str):
        try:
            value = float(value.replace(",", "."))
        except ValueError:
            return None
    if not is_number(value):
        return None
    if 0 <= value <= 10:
        return float(value)
    # IMDb usa un decimal, así que un rating llevado a 0–100 da un entero (62.0 es 6.2).
    # Los 14.5 del crudo no son de esa escala: sus copias duplicadas tienen 5.2, 6.1 o 6.4.
    if 10 < value <= 100 and value == int(value):
        return value / 10
    return None


def detect(movie: Document) -> bool:
    rating = (movie.get("imdb") or {}).get("rating")
    return rating is not None and not (is_number(rating) and 0 <= rating <= 10)


def fix(movie: Document) -> Fix:
    imdb = movie["imdb"]
    return Fix("updated", {"imdb": {**imdb, "rating": parse_imdb_rating(imdb["rating"])}})
