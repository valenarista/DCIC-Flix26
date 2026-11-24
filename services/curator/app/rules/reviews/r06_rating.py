from app.rules.base import Document, Fix, is_int


def is_valid(rating: object) -> bool:
    return is_int(rating) and 1 <= rating <= 5


def parse_rating(value: object) -> int | None:
    """Fuera de 1–5 (0, 6, 10, 100, 999, -1) no hay escala que lo explique: queda None y,
    si la reseña tiene texto, lo infiere L01."""
    if isinstance(value, str):
        try:
            value = int(value.strip())
        except ValueError:
            return None
    return value if is_valid(value) else None


def detect(review: Document) -> bool:
    rating = review.get("rating")
    return rating is not None and not is_valid(rating)


def fix(review: Document) -> Fix:
    return Fix("updated", {"rating": parse_rating(review["rating"])})
