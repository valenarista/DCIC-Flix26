import gzip
from datetime import UTC, datetime
from pathlib import Path

from bson import ObjectId, json_util
from bson.json_util import JSONOptions

NOW = datetime(2026, 11, 23, tzinfo=UTC)
DATASET = Path(__file__).resolve().parents[3] / "dataset"
# Igual que el cliente de shared/mongo.py, que devuelve fechas con zona horaria.
MONGO_LIKE = JSONOptions(tz_aware=True, tzinfo=UTC)


def oid(n: int) -> ObjectId:
    return ObjectId(f"{n:024x}")


def movie(n: int, **fields: object) -> dict:
    return {
        "_id": oid(n),
        "title": "Heat",
        "year": 1995,
        "runtime": 170,
        "genres": ["Action", "Crime"],
        "directors": ["Michael Mann"],
        "imdb": {"rating": 8.2, "votes": 450000, "id": 113277 + n},
        "released": datetime(1995, 12, 15, tzinfo=UTC),
        "rated": "R",
    } | fields


def review(movie_id: ObjectId, **fields: object) -> dict:
    return {
        "_id": ObjectId(),
        "movie_id": movie_id,
        "user_id": "usr_0001",
        "user_name": "Leo Roberts",
        "rating": 4,
        "comment": "Tense and beautifully shot.",
        "date": datetime(2025, 3, 1, tzinfo=UTC),
    } | fields


def load_raw(name: str) -> list[dict]:
    with gzip.open(DATASET / name, "rt", encoding="utf-8") as lines:
        return [json_util.loads(line, json_options=MONGO_LIKE) for line in lines if line.strip()]
