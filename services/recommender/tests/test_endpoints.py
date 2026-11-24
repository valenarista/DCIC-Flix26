from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.catalog import CatalogSnapshot, MovieRecord, ReviewRecord
from app.main import app
from app.model import RecommenderModel


@pytest.fixture
def client():
    app.state.model = None
    app.state.db = None
    app.state.broker = None
    yield TestClient(app)
    app.state.model = None
    app.state.db = None
    app.state.broker = None


def _loaded_model() -> RecommenderModel:
    catalog = CatalogSnapshot(
        movies=[
            MovieRecord(
                movie_id="573a1390f29313caabcd0001",
                title="Inception",
                year=2010,
                poster=None,
                genres=["Sci-Fi", "Action"],
                directors=["Christopher Nolan"],
                cast=["Leonardo DiCaprio"],
                plot="A thief steals secrets through dream sharing.",
                imdb_rating=8.8,
                imdb_votes=2000,
            ),
            MovieRecord(
                movie_id="573a1390f29313caabcd0002",
                title="Tenet",
                year=2020,
                poster=None,
                genres=["Sci-Fi", "Action"],
                directors=["Christopher Nolan"],
                cast=["John David Washington"],
                plot="Time inversion espionage across the world.",
                imdb_rating=7.3,
                imdb_votes=900,
            ),
        ],
        reviews=[
            ReviewRecord(
                user_id="usr_0042",
                movie_id="573a1390f29313caabcd0001",
                rating=5,
                date=datetime(2024, 3, 26, tzinfo=UTC),
            )
        ],
    )
    return RecommenderModel.train(catalog, "cur-test")


def test_health_returns_ok(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_ready_returns_not_ready_without_model(client):
    response = client.get("/ready")
    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "not_ready"
    assert body["checks"]["model"] is False


@pytest.mark.parametrize(
    "path",
    [
        "/recommendations/users/usr_0042",
        "/recommendations/users/usr_0042?k=5",
        "/similar/573a1390f29313caabcd4135",
        "/search?q=matrix&k=10",
        "/model",
    ],
)
def test_internal_endpoints_return_503_model_not_ready(client, path):
    response = client.get(path, headers={"X-Request-ID": "req-test-123"})
    assert response.status_code == 503
    assert response.headers["X-Request-ID"] == "req-test-123"
    body = response.json()
    assert set(body.keys()) == {"error"}
    assert body["error"]["code"] == "MODEL_NOT_READY"
    assert isinstance(body["error"]["message"], str)
    assert body["error"]["message"]


def test_endpoints_serve_when_model_is_loaded(client):
    app.state.model = _loaded_model()
    app.state.db = SimpleNamespace(command=lambda _cmd: _async_ok())
    app.state.broker = SimpleNamespace(connected=SimpleNamespace(is_set=lambda: True))

    ready = client.get("/ready")
    assert ready.status_code == 200
    assert ready.json() == {
        "status": "ready",
        "checks": {"mongo": True, "rabbitmq": True, "model": True},
    }

    recs = client.get("/recommendations/users/usr_0042?k=5")
    assert recs.status_code == 200
    assert recs.json()["items"][0]["movie_id"] == "573a1390f29313caabcd0002"

    sim = client.get("/similar/573a1390f29313caabcd0001?k=5")
    assert sim.status_code == 200
    assert sim.json()["items"][0]["movie_id"] == "573a1390f29313caabcd0002"

    missing_sim = client.get("/similar/unknown-movie")
    assert missing_sim.status_code == 404
    assert missing_sim.json()["error"]["code"] == "MOVIE_NOT_FOUND"

    search = client.get("/search?q=dream+sharing&k=5")
    assert search.status_code == 200
    assert search.json()["items"][0]["movie_id"] == "573a1390f29313caabcd0001"

    model_info = client.get("/model")
    assert model_info.status_code == 200
    assert model_info.json()["catalog_version"] == "cur-test"
    assert model_info.json()["catalog_size"] == 2


async def _async_ok() -> dict[str, int]:
    return {"ok": 1}


@pytest.mark.parametrize(
    "path",
    [
        "/recommendations/users/usr_0042?k=0",
        "/recommendations/users/usr_0042?k=51",
        "/similar/573a1390f29313caabcd4135?k=0",
        "/search",
        "/search?q=",
    ],
)
def test_invalid_query_params_use_standard_error_format(client, path):
    response = client.get(path)
    assert response.status_code == 422
    body = response.json()
    assert set(body.keys()) == {"error"}
    assert body["error"]["code"] == "VALIDATION_ERROR"


def test_unknown_route_uses_standard_error_format(client):
    response = client.get("/does-not-exist")
    assert response.status_code == 404
    body = response.json()
    assert set(body.keys()) == {"error"}
    assert body["error"]["code"] == "NOT_FOUND"
