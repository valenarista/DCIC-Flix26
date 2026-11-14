from typing import Annotated, Literal

from fastapi import APIRouter, Query

from app import fixtures
from app.schemas import MovieSummary, Page, UserSummary
from dcicflix_shared.contracts.documents import Movie, Review

router = APIRouter(prefix="/api", tags=["catalog"])

PageNumber = Annotated[int, Query(ge=1)]
PageSize = Annotated[int, Query(ge=1, le=100)]


@router.get("/movies")
async def list_movies(
    q: str | None = None,
    genre: str | None = None,
    year_from: int | None = None,
    year_to: int | None = None,
    sort: Literal["title", "year", "rating"] = "title",
    page: PageNumber = 1,
    size: PageSize = 20,
) -> Page[MovieSummary]:
    return fixtures.MOVIES_PAGE


@router.get("/genres")
async def list_genres() -> list[str]:
    return fixtures.GENRES


@router.get("/movies/{movie_id}")
async def get_movie(movie_id: str) -> Movie:
    return fixtures.MOVIE


@router.get("/movies/{movie_id}/reviews")
async def list_movie_reviews(
    movie_id: str, page: PageNumber = 1, size: PageSize = 20
) -> Page[Review]:
    return fixtures.REVIEWS_PAGE


@router.get("/users")
async def search_users(q: str = "") -> list[UserSummary]:
    return fixtures.USERS


@router.get("/users/{user_id}/reviews")
async def list_user_reviews(
    user_id: str, page: PageNumber = 1, size: PageSize = 20
) -> Page[Review]:
    return fixtures.REVIEWS_PAGE
