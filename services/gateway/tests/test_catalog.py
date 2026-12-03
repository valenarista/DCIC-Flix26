"""Contra un Mongo real: filtros, orden, colación y agregaciones no se simulan con fiabilidad.
Se saltan solos si no hay MONGO_TEST_URI (el CI levanta un Mongo y la define)."""

import os
from datetime import UTC, datetime
from uuid import uuid4

import httpx
import pytest
from bson import ObjectId
from pymongo import AsyncMongoClient

from app.cache import TtlCache
from app.main import app

MONGO_TEST_URI = os.environ.get("MONGO_TEST_URI")

pytestmark = [
    pytest.mark.anyio,
    pytest.mark.skipif(not MONGO_TEST_URI, reason="MONGO_TEST_URI no definida"),
]

MATRIX = ObjectId("573a1390f29313caabcd0001")
ALIEN = ObjectId("573a1390f29313caabcd0002")
ZORBA = ObjectId("573a1390f29313caabcd0003")
CLEAN_ONLY = "573a1390f29313caabcd0009"
STATE_RAW = {"_id": "pipeline", "catalog": {"active": "raw", "version": None}}
STATE_CLEAN = {"_id": "pipeline", "catalog": {"active": "clean", "version": "cur-1"}}


def raw_movies() -> list[dict]:
    return [
        {
            "_id": MATRIX,
            "title": "   The  Matrix ",
            "year": "1999è",
            "genres": "Action, Sci-Fi",
            "runtime": "136 min",
            "rated": " r ",
            "imdb": {"rating": "8,7", "votes": "1,234", "id": 133093},
            "poster": "https://img/matrix.jpg",
            "directors": "Lana Wachowski",
            "released": datetime(1999, 3, 31, tzinfo=UTC),
            "tomatoes": {"production": "Warner"},
        },
        {
            "_id": ALIEN,
            "title": "Alien",
            "year": 1979,
            "genres": ["Horror", "Sci-Fi"],
            "runtime": -117,
            "imdb": {"rating": 85, "votes": 900},
            "poster": "",
        },
        {"_id": ZORBA, "title": "zorba the greek", "year": None, "imdb": {"rating": ""}},
    ]


def raw_reviews() -> list[dict]:
    return [
        {
            "_id": ObjectId("6af3753e68313c9a2da10001"),
            "movie_id": MATRIX,
            "user_id": "usr_0001",
            "user_name": "Ana Paz",
            "user_email": "ana@secreto.example",
            "rating": "4",
            "comment": "Una joya.",
            "date": "06/04/2024",
        },
        {
            "_id": ObjectId("6af3753e68313c9a2da10002"),
            "movie_id": MATRIX,
            "user_id": "usr_0002",
            "user_name": "Beto Gil",
            "user_email": "beto@secreto.example",
            "rating": None,
            "comment": "Me encantó la acción.",
            "date": 1707057516000,
        },
        {
            "_id": ObjectId("6af3753e68313c9a2da10003"),
            "movie_id": MATRIX,
            "user_id": "usr_0001",
            "user_name": "Ana Paz",
            "user_email": "ana@secreto.example",
            "rating": 0,
            "comment": "Se ve mal.",
            "date": "mañana quizás",
        },
    ]


def clean_movies() -> list[dict]:
    return [
        {
            "_id": CLEAN_ONLY,
            "title": "Heat",
            "year": 1995,
            "genres": ["Crime", "Drama"],
            "imdb": {"rating": 8.3, "votes": 1500},
        },
        {
            "_id": "573a1390f29313caabcd0008",
            "title": "alien resurrection",
            "year": 1997,
            "genres": ["Horror"],
            "imdb": {"rating": 6.2, "votes": 300},
        },
    ]


def clean_review(n: int) -> dict:
    return {
        "_id": f"5a9427648b0beebeb69579e{n}",
        "user_id": "usr_0042",
        "user_name": "Leo Roberts",
        "movie_id": CLEAN_ONLY,
        "rating": 4,
        "rating_source": "original",
        "text": f"Reseña {n}",
        "date": datetime(2024, 1, n, tzinfo=UTC),
        "source": "seed",
        "interaction_id": None,
    }


@pytest.fixture
async def mongo():
    client = AsyncMongoClient(MONGO_TEST_URI, tz_aware=True)
    suffix = uuid4().hex
    raw_db, clean_db = client[f"raw_{suffix}"], client[f"clean_{suffix}"]
    await raw_db.movies.insert_many(raw_movies())
    await raw_db.reviews.insert_many(raw_reviews())
    await clean_db.movies.insert_many(clean_movies())
    await clean_db.reviews.insert_many([clean_review(n) for n in range(1, 6)])
    app.state.db = clean_db
    app.state.raw_db = raw_db
    app.state.cache = TtlCache()
    yield clean_db
    await client.drop_database(raw_db.name)
    await client.drop_database(clean_db.name)
    await client.close()


async def set_state(db, state: dict) -> None:
    # El estado vive en la misma base que el catálogo limpio, como en producción.
    await db.system_state.replace_one({"_id": "pipeline"}, state, upsert=True)


@pytest.fixture
async def api(mongo):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


@pytest.fixture
async def raw_api(api, mongo):
    await set_state(mongo, STATE_RAW)
    return api


@pytest.fixture
async def clean_api(api, mongo):
    await set_state(mongo, STATE_CLEAN)
    return api


async def test_raw_movies_are_normalized_with_the_curator_parsers(raw_api):
    page = (await raw_api.get("/api/movies?sort=title")).json()

    assert page["total"] == 3
    titles = [movie["title"] for movie in page["items"]]
    assert titles == ["Alien", "The Matrix", "zorba the greek"]
    matrix = page["items"][1]
    assert matrix["year"] == 1999
    assert matrix["genres"] == ["Action", "Sci-Fi"]
    assert matrix["imdb_rating"] == 8.7
    assert page["items"][0]["imdb_rating"] == 8.5
    assert page["items"][0]["poster"] is None
    assert page["items"][2]["year"] is None


async def test_raw_search_filters_and_pagination(raw_api):
    found = (await raw_api.get("/api/movies?q=MATR")).json()["items"]
    assert [movie["title"] for movie in found] == ["The Matrix"]
    sci_fi = (await raw_api.get("/api/movies?genre=Sci-Fi")).json()
    assert {movie["title"] for movie in sci_fi["items"]} == {"The Matrix", "Alien"}
    assert (await raw_api.get("/api/movies?genre=Action")).json()["total"] == 1
    assert (await raw_api.get("/api/movies?year_from=1970&year_to=1980")).json()["total"] == 1
    second = (await raw_api.get("/api/movies?page=2&size=2")).json()
    assert (second["total"], second["page"], len(second["items"])) == (3, 2, 1)
    # Los caracteres de regex en la búsqueda se toman literalmente.
    assert (await raw_api.get("/api/movies?q=(")).json()["total"] == 0


async def test_raw_genres_are_split_and_deduplicated(raw_api):
    assert (await raw_api.get("/api/genres")).json() == ["Action", "Horror", "Sci-Fi"]


async def test_raw_movie_detail_is_normalized(raw_api):
    movie = (await raw_api.get(f"/api/movies/{MATRIX}")).json()

    assert movie["id"] == str(MATRIX)
    assert (movie["title"], movie["year"], movie["runtime"]) == ("The Matrix", 1999, 136)
    assert movie["rated"] == "R"
    assert movie["directors"] == ["Lana Wachowski"]
    assert movie["imdb"] == {"rating": 8.7, "votes": 1234, "id": 133093}
    assert "tomatoes" not in movie
    assert (await raw_api.get(f"/api/movies/{ALIEN}")).json()["runtime"] == 117


@pytest.mark.parametrize("movie_id", ["no-es-un-id", "ffffffffffffffffffffffff"])
async def test_unknown_movie_is_404(raw_api, movie_id):
    for path in (f"/api/movies/{movie_id}", f"/api/movies/{movie_id}/reviews"):
        response = await raw_api.get(path)
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "MOVIE_NOT_FOUND"


async def test_raw_reviews_are_readable_and_never_expose_emails(raw_api):
    response = await raw_api.get(f"/api/movies/{MATRIX}/reviews")

    assert "secreto.example" not in response.text
    assert "user_email" not in response.text
    reviews = {review["text"]: review for review in response.json()["items"]}
    ana = reviews["Una joya."]
    assert (ana["rating"], ana["rating_source"]) == (4, "original")
    assert ana["date"].startswith("2024-04-06")
    beto = reviews["Me encantó la acción."]
    assert (beto["rating"], beto["rating_source"]) == (None, None)
    assert beto["date"].startswith("2024-02-04")
    unreadable = reviews["Se ve mal."]
    assert unreadable["rating"] is None
    assert unreadable["date"] is None
    assert response.json()["total"] == 3


async def test_users_are_counted_searched_and_limited(raw_api):
    users = (await raw_api.get("/api/users")).json()
    assert users == [
        {"user_id": "usr_0001", "user_name": "Ana Paz", "review_count": 2},
        {"user_id": "usr_0002", "user_name": "Beto Gil", "review_count": 1},
    ]
    assert [u["user_id"] for u in (await raw_api.get("/api/users?q=beto")).json()] == ["usr_0002"]
    assert [u["user_id"] for u in (await raw_api.get("/api/users?q=0001")).json()] == ["usr_0001"]
    assert len((await raw_api.get("/api/users?limit=1")).json()) == 1
    assert (await raw_api.get("/api/users?limit=0")).status_code == 422
    history = (await raw_api.get("/api/users/usr_0001/reviews")).json()
    assert history["total"] == 2
    assert (await raw_api.get("/api/users/usr_9999/reviews")).json()["items"] == []


async def test_clean_catalog_is_served_once_it_is_published(clean_api):
    by_year = (await clean_api.get("/api/movies?sort=year")).json()["items"]
    assert [movie["title"] for movie in by_year] == ["alien resurrection", "Heat"]
    by_rating = (await clean_api.get("/api/movies?sort=rating")).json()["items"]
    assert [movie["title"] for movie in by_rating] == ["Heat", "alien resurrection"]
    by_title = (await clean_api.get("/api/movies?sort=title")).json()["items"]
    assert [movie["title"] for movie in by_title] == ["alien resurrection", "Heat"]
    assert (await clean_api.get("/api/genres")).json() == ["Crime", "Drama", "Horror"]
    assert (await clean_api.get("/api/movies?genre=Drama")).json()["total"] == 1
    lowercase = (await clean_api.get("/api/movies?genre=drama")).json()
    assert lowercase["total"] == 1
    assert [movie["title"] for movie in lowercase["items"]] == ["Heat"]
    assert (await clean_api.get(f"/api/movies/{MATRIX}")).status_code == 404
    assert (await clean_api.get(f"/api/movies/{CLEAN_ONLY}")).json()["title"] == "Heat"


async def test_clean_reviews_are_paginated_newest_first(clean_api):
    first = (await clean_api.get(f"/api/movies/{CLEAN_ONLY}/reviews?size=2")).json()
    assert [review["text"] for review in first["items"]] == ["Reseña 5", "Reseña 4"]
    assert first["total"] == 5
    last = (await clean_api.get(f"/api/movies/{CLEAN_ONLY}/reviews?size=2&page=3")).json()
    assert [review["text"] for review in last["items"]] == ["Reseña 1"]
    review = first["items"][0]
    assert (review["source"], review["rating_source"]) == ("seed", "original")


async def test_movie_reviews_can_be_filtered_by_user(api, mongo):
    await set_state(mongo, STATE_CLEAN)
    path = f"/api/movies/{CLEAN_ONLY}/reviews"

    mine = (await api.get(f"{path}?user_id=usr_0042")).json()
    nobody = (await api.get(f"{path}?user_id=usr_9999")).json()

    assert mine["total"] == 5
    assert (nobody["total"], nobody["items"]) == (0, [])


async def test_merged_duplicate_resolves_to_the_canonical_movie(api, mongo):
    await set_state(mongo, STATE_CLEAN)
    merged = "573a1390f29313caabcd00aa"
    await mongo.movies.update_one({"_id": CLEAN_ONLY}, {"$set": {"merged_from": [merged]}})

    response = await api.get(f"/api/movies/{merged}")

    assert response.status_code == 200
    assert response.json()["id"] == CLEAN_ONLY
    assert (await api.get("/api/movies/573a1390f29313caabcd00bb")).status_code == 404


async def test_catalog_switches_when_the_state_changes(api, mongo):
    await set_state(mongo, STATE_RAW)
    assert (await api.get("/api/movies")).json()["total"] == 3
    await set_state(mongo, STATE_CLEAN)
    assert (await api.get("/api/movies")).json()["total"] == 2


async def test_genres_cache_is_invalidated_by_a_new_catalog_version(api, mongo):
    await set_state(mongo, STATE_CLEAN)
    assert (await api.get("/api/genres")).json() == ["Crime", "Drama", "Horror"]
    await mongo.movies.insert_one(
        {"_id": "573a1390f29313caabcd0007", "title": "Up", "genres": ["Animation"]}
    )

    assert (await api.get("/api/genres")).json() == ["Crime", "Drama", "Horror"]
    await set_state(mongo, {**STATE_CLEAN, "catalog": {"active": "clean", "version": "cur-2"}})
    assert "Animation" in (await api.get("/api/genres")).json()
