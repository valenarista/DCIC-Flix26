import asyncio

import httpx
import pytest
from fastapi.testclient import TestClient
from pymongo.errors import ServerSelectionTimeoutError

from app.main import app

READY = {
    "_id": "pipeline",
    "curation": {"status": "done"},
    "catalog": {"active": "clean", "version": "cur-1"},
    "recommender": {"status": "ready", "catalog_version": "cur-1"},
}
INDEXING = {**READY, "recommender": {"status": "training", "catalog_version": "cur-1"}}

HEAT = "573a1390f29313caabcd0001"
ITEM = {
    "movie_id": "573a1390f29313caabcd0002",
    "title": "Collateral",
    "year": 2004,
    "poster": None,
    "genres": ["Crime", "Thriller"],
    "imdb_rating": 7.5,
    "score": 0.83,
    "reason": "Porque valoraste alto Heat",
}
CATALOG = [
    {
        "_id": HEAT,
        "title": "Heat",
        "year": 1995,
        "genres": ["Crime"],
        "imdb": {"rating": 8.3, "votes": 1500},
    },
    {
        "_id": "573a1390f29313caabcd0002",
        "title": "Collateral",
        "year": 2004,
        "genres": ["Crime"],
        "imdb": {"rating": 7.5, "votes": 1200},
    },
    {
        "_id": "573a1390f29313caabcd0003",
        "title": "Superbad",
        "year": 2007,
        "genres": ["Comedy"],
        "imdb": {"rating": 7.6, "votes": 1000},
    },
    {
        "_id": "573a1390f29313caabcd0004",
        "title": "Obscure",
        "year": 2010,
        "genres": ["Crime"],
        "imdb": {"rating": 9.9, "votes": 3},
    },
]


class FakeCursor:
    def __init__(self, docs: list[dict]) -> None:
        self._docs = docs

    def sort(self, key: str, direction: int) -> "FakeCursor":
        def value(doc):
            node = doc
            for part in key.split("."):
                node = node.get(part, {})
            return node

        self._docs.sort(key=value, reverse=direction < 0)
        return self

    def limit(self, n: int) -> "FakeCursor":
        self._docs = self._docs[:n]
        return self

    async def to_list(self, length: int) -> list[dict]:
        return self._docs[:length]


def _matches(doc: dict, query: dict) -> bool:
    """Solo los operadores que usa el fallback del router."""
    if doc["imdb"]["votes"] < query["imdb.votes"]["$gte"]:
        return False
    if doc["_id"] == query.get("_id", {}).get("$ne"):
        return False
    return "genres" not in query or bool(set(doc["genres"]) & set(query["genres"]["$in"]))


class FakeCollection:
    def __init__(self, docs: list[dict], *, broken: bool = False) -> None:
        self._docs = docs
        self._broken = broken

    async def find_one(self, query: dict, _projection: dict | None = None) -> dict | None:
        if self._broken:
            raise ServerSelectionTimeoutError("mongo down")
        return next((dict(d) for d in self._docs if d["_id"] == query["_id"]), None)

    def find(self, query: dict, _projection: dict | None = None) -> FakeCursor:
        return FakeCursor([dict(d) for d in self._docs if _matches(d, query)])


class FakeDatabase:
    def __init__(
        self, state: dict, *, state_broken: bool = False, catalog: list[dict] | None = None
    ) -> None:
        self.system_state = FakeCollection([state], broken=state_broken)
        self.movies = FakeCollection(CATALOG if catalog is None else catalog)


@pytest.fixture(autouse=True)
def _cleanup_app_state():
    yield
    client = getattr(app.state, "recommender_client", None)
    if client is not None:
        asyncio.run(client.aclose())
    app.state.db = None
    app.state.status_hub = None
    app.state.recommender_client = None
    app.state.recommender_down_until = 0.0


@pytest.fixture
def calls():
    return []


def _client(
    state: dict, handler, *, state_broken: bool = False, catalog: list[dict] | None = None
) -> TestClient:
    app.state.db = FakeDatabase(state, state_broken=state_broken, catalog=catalog)
    app.state.recommender_client = httpx.AsyncClient(
        base_url="http://recommender:8000", transport=httpx.MockTransport(handler)
    )
    app.state.recommender_down_until = 0.0
    return TestClient(app)


def _recommender_ok(calls):
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if request.url.path.startswith("/recommendations/users/"):
            return httpx.Response(
                200,
                json={
                    "user_id": "usr_0042",
                    "model_version": "rec-cur-1-x",
                    "fallback": False,
                    "items": [ITEM],
                },
            )
        if request.url.path == f"/similar/{HEAT}":
            return httpx.Response(
                200, json={"movie_id": HEAT, "model_version": "rec-cur-1-x", "items": [ITEM]}
            )
        return httpx.Response(
            404, json={"error": {"code": "MOVIE_NOT_FOUND", "message": "no existe"}}
        )

    return handler


def _recommender_down(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("connection refused", request=request)


def test_user_recommendations_are_proxied_with_card_data_and_request_id(calls):
    client = _client(READY, _recommender_ok(calls))
    response = client.get(
        "/api/recommendations/users/usr_0042?k=5", headers={"X-Request-ID": "req-1"}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["fallback"] is False
    assert body["model_version"] == "rec-cur-1-x"
    assert body["items"][0] == {
        "movie": {
            "id": ITEM["movie_id"],
            "title": "Collateral",
            "year": 2004,
            "genres": ["Crime", "Thriller"],
            "poster": None,
            "imdb_rating": 7.5,
        },
        "score": 0.83,
        "explanation": "Porque valoraste alto Heat",
    }
    assert calls[0].url.params["k"] == "5"
    assert calls[0].headers["X-Request-ID"] == "req-1"


def test_similar_movies_are_proxied_and_unknown_movie_is_404(calls):
    client = _client(READY, _recommender_ok(calls))
    assert (
        client.get(f"/api/recommendations/movies/{HEAT}/similar").json()["items"][0]["movie"][
            "title"
        ]
        == "Collateral"
    )

    missing = client.get("/api/recommendations/movies/573a1390f29313caabcd9999/similar")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "MOVIE_NOT_FOUND"


def test_recommendations_are_blocked_before_ready(calls):
    client = _client(INDEXING, _recommender_ok(calls))
    response = client.get("/api/recommendations/users/usr_0042")

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "CATALOG_NOT_READY"
    assert response.headers["Retry-After"] == "10"
    assert calls == []


def test_recommendations_are_blocked_during_warm_start_grace_window(calls):
    class StartingHub:
        def starting_up(self) -> bool:
            return True

    app.state.status_hub = StartingHub()
    client = _client(READY, _recommender_ok(calls))
    response = client.get("/api/recommendations/users/usr_0042")

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "CATALOG_NOT_READY"
    assert response.headers["Retry-After"] == "10"
    assert calls == []


def test_unreadable_state_is_503(calls):
    client = _client(READY, _recommender_ok(calls), state_broken=True)
    response = client.get("/api/recommendations/users/usr_0042")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "STATE_UNAVAILABLE"


def test_recommender_down_falls_back_to_well_voted_popular_movies():
    client = _client(READY, _recommender_down)
    body = client.get("/api/recommendations/users/usr_0042?k=2").json()

    assert body["fallback"] is True
    assert [item["movie"]["title"] for item in body["items"]] == ["Heat", "Superbad"]
    assert body["items"][0]["explanation"] == "Popular en el catálogo"


def test_recommender_down_falls_back_to_popular_in_the_same_genres():
    client = _client(READY, _recommender_down)
    body = client.get(f"/api/recommendations/movies/{HEAT}/similar").json()

    assert body["fallback"] is True
    assert [item["movie"]["title"] for item in body["items"]] == ["Collateral"]


def test_recommender_not_ready_also_falls_back():
    def not_ready(_: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"error": {"code": "MODEL_NOT_READY", "message": "..."}})

    client = _client(READY, not_ready)
    assert client.get("/api/recommendations/users/usr_0042").json()["fallback"] is True


def test_after_a_failure_the_recommender_is_skipped_for_a_while(calls):
    def flaky(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        raise httpx.ConnectTimeout("timed out", request=request)

    client = _client(READY, flaky)
    assert client.get("/api/recommendations/users/usr_0042").json()["fallback"] is True
    assert client.get("/api/recommendations/users/usr_0042").json()["fallback"] is True
    assert len(calls) == 1

    app.state.recommender_down_until = 0.0
    client.get("/api/recommendations/users/usr_0042")
    assert len(calls) == 2


def test_recommender_down_falls_back_to_general_popular_when_movie_has_no_genres():
    no_genres_id = "573a1390f29313caabcd0005"
    catalog = [
        *CATALOG,
        {
            "_id": no_genres_id,
            "title": "Untitled",
            "year": 2020,
            "genres": [],
            "imdb": {"rating": 7.0, "votes": 100},
        },
    ]
    client = _client(READY, _recommender_down, catalog=catalog)
    body = client.get(f"/api/recommendations/movies/{no_genres_id}/similar?k=2").json()

    assert body["fallback"] is True
    assert [item["movie"]["title"] for item in body["items"]] == ["Heat", "Superbad"]
    assert body["items"][0]["explanation"] == "Popular en el catálogo"


def test_recommender_down_falls_back_to_general_popular_when_genre_has_no_matches():
    rare_id = "573a1390f29313caabcd0006"
    catalog = [
        *CATALOG,
        {
            "_id": rare_id,
            "title": "Rare Noir",
            "year": 1945,
            "genres": ["Film-Noir"],
            "imdb": {"rating": 8.0, "votes": 50},
        },
    ]
    client = _client(READY, _recommender_down, catalog=catalog)
    body = client.get(f"/api/recommendations/movies/{rare_id}/similar?k=2").json()

    assert body["fallback"] is True
    assert [item["movie"]["title"] for item in body["items"]] == ["Heat", "Superbad"]
    assert body["items"][0]["explanation"] == "Popular en el catálogo"
