from app.main import app

# PLAN.md §5.1 (APIs internas del recommender)
EXPECTED_ENDPOINTS = {
    ("GET", "/recommendations/users/{user_id}"),
    ("GET", "/similar/{movie_id}"),
    ("GET", "/search"),
    ("GET", "/model"),
}


def test_openapi_lists_every_internal_endpoint():
    documented = {
        (method.upper(), path)
        for path, operations in app.openapi()["paths"].items()
        for method in operations
    }
    assert documented == EXPECTED_ENDPOINTS
