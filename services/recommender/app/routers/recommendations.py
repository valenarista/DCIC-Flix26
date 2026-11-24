from typing import Annotated

from fastapi import APIRouter, Query, Request

from app.errors import ApiError
from app.model import RecommenderModel
from dcicflix_shared.contracts.recommender import (
    ModelInfoResponse,
    SearchResponse,
    SimilarMoviesResponse,
    UserRecommendationsResponse,
)

router = APIRouter(tags=["recommendations"])

TopK = Annotated[int, Query(ge=1, le=50)]
SearchQuery = Annotated[str, Query(min_length=1)]


def _require_model(request: Request) -> RecommenderModel:
    model = getattr(request.app.state, "model", None)
    if model is None:
        raise ApiError(
            status_code=503,
            code="MODEL_NOT_READY",
            message="El modelo de recomendaciones todavía no está cargado",
        )
    return model


@router.get("/recommendations/users/{user_id}")
async def recommend_for_user(
    request: Request, user_id: str, k: TopK = 10
) -> UserRecommendationsResponse:
    return _require_model(request).recommend_for_user(user_id, k)


@router.get("/similar/{movie_id}")
async def similar_movies(request: Request, movie_id: str, k: TopK = 10) -> SimilarMoviesResponse:
    model = _require_model(request)
    try:
        return model.similar_movies(movie_id, k)
    except KeyError as exc:
        raise ApiError(
            status_code=404,
            code="MOVIE_NOT_FOUND",
            message=f"Película no encontrada en el catálogo indexado: {movie_id}",
        ) from exc


@router.get("/search")
async def search_movies(request: Request, q: SearchQuery, k: TopK = 10) -> SearchResponse:
    return _require_model(request).search(q, k)


@router.get("/model")
async def get_model_info(request: Request) -> ModelInfoResponse:
    return _require_model(request).info
