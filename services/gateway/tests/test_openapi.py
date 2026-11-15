from app.main import app

# PLAN.md §5.1
EXPECTED_ENDPOINTS = {
    ("GET", "/api/status"),
    ("GET", "/api/status/stream"),
    ("GET", "/api/movies"),
    ("GET", "/api/genres"),
    ("GET", "/api/movies/{movie_id}"),
    ("GET", "/api/movies/{movie_id}/reviews"),
    ("GET", "/api/users"),
    ("GET", "/api/users/{user_id}/reviews"),
    ("POST", "/api/interactions"),
    ("GET", "/api/interactions/{interaction_id}"),
    ("GET", "/api/recommendations/users/{user_id}"),
    ("GET", "/api/recommendations/movies/{movie_id}/similar"),
    ("GET", "/api/audit/summary"),
    ("GET", "/api/audit/events"),
    ("POST", "/api/translate"),
    ("POST", "/api/chat"),
}


def test_openapi_lists_every_public_endpoint():
    documented = {
        (method.upper(), path)
        for path, operations in app.openapi()["paths"].items()
        for method in operations
    }
    assert documented == EXPECTED_ENDPOINTS
