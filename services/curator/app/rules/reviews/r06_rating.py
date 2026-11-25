from app.rules.base import Document, Fix
from dcicflix_shared.normalize import is_valid_rating, parse_rating


def detect(review: Document) -> bool:
    rating = review.get("rating")
    return rating is not None and not is_valid_rating(rating)


def fix(review: Document) -> Fix:
    return Fix("updated", {"rating": parse_rating(review["rating"])})
