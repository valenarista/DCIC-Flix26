from typing import Annotated

from fastapi import APIRouter, Query

from app.errors import ApiError
from dcicflix_shared.contracts.recommender import (
    ModelInfoResponse,
    SearchResponse,
    SimilarMoviesResponse,
    UserRecommendationsResponse,
)

router = APIRouter(tags=["recommendations"])

TopK = Annotated[int, Query(ge=1, le=50)]
SearchQuery = Annotated[str, Query(min_length=1)]


def _model_not_ready() -> ApiError:
    return ApiError(
        status_code=503,
        code="MODEL_NOT_READY",
        message="El modelo de recomendaciones todavía no está cargado",
    )


@router.get("/recommendations/users/{user_id}")
async def recommend_for_user(user_id: str, k: TopK = 10) -> UserRecommendationsResponse:
    raise _model_not_ready()


@router.get("/similar/{movie_id}")
async def similar_movies(movie_id: str, k: TopK = 10) -> SimilarMoviesResponse:
    raise _model_not_ready()


@router.get("/search")
async def search_movies(q: SearchQuery, k: TopK = 10) -> SearchResponse:
    raise _model_not_ready()


@router.get("/model")
async def get_model_info() -> ModelInfoResponse:
    raise _model_not_ready()
