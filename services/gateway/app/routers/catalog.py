from itertools import islice
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request

from app.adapters.catalog import CatalogReader, SortKey
from app.errors import ApiError
from app.schemas import MovieSummary, Page, ReviewItem, UserSummary
from dcicflix_shared.contracts.documents import Movie
from dcicflix_shared.state import read_state

GENRES_TTL_S = 300
USERS_TTL_S = 30

router = APIRouter(prefix="/api", tags=["catalog"])

PageNumber = Annotated[int, Query(ge=1)]
PageSize = Annotated[int, Query(ge=1, le=100)]


async def get_catalog(request: Request) -> CatalogReader:
    """Mientras se cura el catálogo activo es el crudo; al publicarse pasa al limpio."""
    catalog = (await read_state(request.app.state.db)).catalog
    raw = catalog.active == "raw"
    return CatalogReader(
        request.app.state.raw_db if raw else request.app.state.db,
        raw=raw,
        cache_key=f"{catalog.active}:{catalog.version}",
    )


Catalog = Annotated[CatalogReader, Depends(get_catalog)]


def movie_not_found() -> ApiError:
    return ApiError(404, "MOVIE_NOT_FOUND", "Película no encontrada en el catálogo")


@router.get("/movies")
async def list_movies(
    catalog: Catalog,
    q: str | None = None,
    genre: str | None = None,
    year_from: int | None = None,
    year_to: int | None = None,
    sort: Literal["title", "year", "rating"] = "title",
    page: PageNumber = 1,
    size: PageSize = 20,
) -> Page[MovieSummary]:
    sort_key: SortKey = sort
    return await catalog.list_movies(
        q=q, genre=genre, year_from=year_from, year_to=year_to, sort=sort_key, page=page, size=size
    )


@router.get("/genres")
async def list_genres(request: Request, catalog: Catalog) -> list[str]:
    return await request.app.state.cache.get(
        ("genres", catalog.cache_key), catalog.list_genres, GENRES_TTL_S
    )


@router.get("/movies/{movie_id}")
async def get_movie(movie_id: str, catalog: Catalog) -> Movie:
    movie = await catalog.get_movie(movie_id)
    if movie is None:
        raise movie_not_found()
    return movie


@router.get("/movies/{movie_id}/reviews")
async def list_movie_reviews(
    movie_id: str,
    catalog: Catalog,
    page: PageNumber = 1,
    size: PageSize = 20,
    user_id: str | None = None,
) -> Page[ReviewItem]:
    """Con `user_id` devuelve solo la reseña de ese usuario, para precargar el formulario."""
    reviews = await catalog.movie_reviews(movie_id, page, size, user_id)
    if reviews is None:
        raise movie_not_found()
    return reviews


@router.get("/users")
async def search_users(
    request: Request,
    catalog: Catalog,
    q: str = "",
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> list[UserSummary]:
    """Los ~2.000 usuarios caben en memoria: se filtra acá y no en Mongo, para que el
    buscador del selector responda al instante mientras se escribe."""
    users = await request.app.state.cache.get(
        ("users", catalog.cache_key), catalog.list_users, USERS_TTL_S
    )
    term = q.strip().casefold()
    matches = (
        user
        for user in users
        if not term or term in user.user_id.casefold() or term in user.user_name.casefold()
    )
    return list(islice(matches, limit))


@router.get("/users/{user_id}/reviews")
async def list_user_reviews(
    user_id: str, catalog: Catalog, page: PageNumber = 1, size: PageSize = 20
) -> Page[ReviewItem]:
    return await catalog.user_reviews(user_id, page, size)
