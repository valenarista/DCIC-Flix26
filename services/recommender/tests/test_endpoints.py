import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture
def client():
    app.state.model = None
    return TestClient(app)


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
