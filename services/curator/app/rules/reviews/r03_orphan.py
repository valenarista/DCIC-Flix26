from bson import ObjectId

from app.rules.base import Document, Fix
from app.rules.reviews.r02_movie_id import resolve


def detect(review: Document, canonical: dict[ObjectId, ObjectId]) -> bool:
    return resolve(review.get("movie_id"), canonical) is None


def fix(review: Document) -> Fix:
    return Fix("deleted")
