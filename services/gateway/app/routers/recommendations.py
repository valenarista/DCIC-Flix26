from typing import Annotated

from fastapi import APIRouter, Query

from app import fixtures
from app.schemas import Recommendation

router = APIRouter(prefix="/api/recommendations", tags=["recommendations"])

TopK = Annotated[int, Query(ge=1, le=50)]


@router.get("/users/{user_id}")
async def recommend_for_user(user_id: str, k: TopK = 10) -> list[Recommendation]:
    return fixtures.RECOMMENDATIONS


@router.get("/movies/{movie_id}/similar")
async def similar_movies(movie_id: str, k: TopK = 10) -> list[Recommendation]:
    return fixtures.RECOMMENDATIONS
