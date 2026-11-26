"""Proxy hacia el recommender (PLAN.md §5.1, §7.3) con fallback a populares si no
responde (fase DEGRADED de §4.3)."""

import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated
from urllib.parse import quote

import httpx
from fastapi import APIRouter, Depends, FastAPI, Query, Request
from pydantic import BaseModel, ValidationError
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import PyMongoError

from app.config import Settings
from app.errors import ApiError
from app.schemas import MovieSummary, Recommendation, RecommendationList
from app.status import build_status
from dcicflix_shared.contracts.recommender import (
    RecommendedItem,
    SimilarMoviesResponse,
    UserRecommendationsResponse,
)
from dcicflix_shared.logging import correlation_id_var
from dcicflix_shared.middleware import REQUEST_ID_HEADER
from dcicflix_shared.state import read_state

# El recommender responde desde memoria en milisegundos: si tarda más de esto está
# caído o reiniciando, y conviene degradar a populares antes que colgar la página.
RECOMMENDER_TIMEOUT = httpx.Timeout(1.0, connect=0.5)
# Con el recommender caído cada intento paga el timeout de conexión (~0,5 s medidos):
# después de una falla se va directo a populares durante unos segundos.
CIRCUIT_OPEN_SECONDS = 5.0
RETRY_AFTER_SECONDS = "10"
FALLBACK_MIN_VOTES = 1000
FALLBACK_PROJECTION = {"title": 1, "year": 1, "genres": 1, "poster": 1, "imdb": 1}
FALLBACK_REASON = "Popular en el catálogo"
FALLBACK_SIMILAR_REASON = "Popular en sus géneros"

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    # Cliente persistente: keep-alive evita pagar una conexión TCP por request (§7.3).
    async with httpx.AsyncClient(
        base_url=Settings().recommender_url, timeout=RECOMMENDER_TIMEOUT
    ) as client:
        app.state.recommender_client = client
        app.state.recommender_down_until = 0.0
        yield


async def require_recommendations(request: Request) -> None:
    """Segunda capa del bloqueo por fase (§4.3): la UI deshabilita, la API rechaza."""
    try:
        state = await read_state(request.app.state.db)
    except PyMongoError as exc:
        raise ApiError(503, "STATE_UNAVAILABLE", "No se pudo leer el estado del sistema") from exc
    if not build_status(state).features.recommendations:
        raise ApiError(
            503,
            "CATALOG_NOT_READY",
            "Las recomendaciones se habilitan cuando el catálogo y el modelo están listos",
            headers={"Retry-After": RETRY_AFTER_SECONDS},
        )


router = APIRouter(
    prefix="/api/recommendations",
    tags=["recommendations"],
    lifespan=lifespan,
    dependencies=[Depends(require_recommendations)],
)

TopK = Annotated[int, Query(ge=1, le=50)]


def _to_public(item: RecommendedItem) -> Recommendation:
    return Recommendation(
        movie=MovieSummary(
            id=item.movie_id,
            title=item.title,
            year=item.year,
            genres=item.genres,
            poster=item.poster,
            imdb_rating=item.imdb_rating,
        ),
        score=item.score,
        explanation=item.reason,
    )


async def _ask_recommender[T: BaseModel](
    request: Request, path: str, k: int, response_model: type[T]
) -> T | None:
    """None si el recommender no está disponible; un 404 se propaga como tal."""
    state = request.app.state
    if time.monotonic() < state.recommender_down_until:
        return None
    try:
        response = await state.recommender_client.get(
            path,
            params={"k": k},
            headers={REQUEST_ID_HEADER: correlation_id_var.get() or ""},
        )
    except httpx.HTTPError as exc:
        failure = f"unreachable ({exc.__class__.__name__})"
    else:
        if response.status_code == 404:
            raise ApiError(404, "MOVIE_NOT_FOUND", "Película no encontrada en el catálogo")
        if response.status_code == 200:
            try:
                return response_model.model_validate_json(response.content)
            except ValidationError:
                failure = "invalid payload"
        else:
            failure = f"status {response.status_code}"
    logger.warning("recommender %s, falling back for %.0f s", failure, CIRCUIT_OPEN_SECONDS)
    state.recommender_down_until = time.monotonic() + CIRCUIT_OPEN_SECONDS
    return None


async def _popular_from_catalog(
    db: AsyncDatabase, k: int, *, similar_to: str | None = None
) -> RecommendationList:
    base_query: dict = {"imdb.votes": {"$gte": FALLBACK_MIN_VOTES}}
    docs: list[dict] = []
    reason = FALLBACK_REASON
    try:
        if similar_to is not None:
            movie = await db.movies.find_one({"_id": similar_to}, {"genres": 1})
            if movie is None:
                raise ApiError(404, "MOVIE_NOT_FOUND", "Película no encontrada en el catálogo")
            base_query["_id"] = {"$ne": similar_to}
            genres = movie.get("genres") or []
            if genres:
                cursor = (
                    db.movies.find({**base_query, "genres": {"$in": genres}}, FALLBACK_PROJECTION)
                    .sort("imdb.rating", -1)
                    .limit(k)
                )
                docs = await cursor.to_list(length=k)
                if docs:
                    reason = FALLBACK_SIMILAR_REASON
        if not docs:
            cursor = (
                db.movies.find(base_query, FALLBACK_PROJECTION).sort("imdb.rating", -1).limit(k)
            )
            docs = await cursor.to_list(length=k)
    except PyMongoError as exc:
        raise ApiError(
            503, "RECOMMENDER_UNAVAILABLE", "No hay recomendaciones disponibles por ahora"
        ) from exc

    items = []
    for doc in docs:
        rating = (doc.get("imdb") or {}).get("rating")
        items.append(
            Recommendation(
                movie=MovieSummary(
                    id=str(doc["_id"]),
                    title=doc["title"],
                    year=doc.get("year"),
                    genres=doc.get("genres", []),
                    poster=doc.get("poster"),
                    imdb_rating=rating,
                ),
                score=round(rating / 10, 4) if rating is not None else 0.0,
                explanation=reason,
            )
        )
    return RecommendationList(items=items, fallback=True)


@router.get("/users/{user_id}")
async def recommend_for_user(request: Request, user_id: str, k: TopK = 10) -> RecommendationList:
    payload = await _ask_recommender(
        request, f"/recommendations/users/{quote(user_id, safe='')}", k, UserRecommendationsResponse
    )
    if payload is None:
        return await _popular_from_catalog(request.app.state.db, k)
    return RecommendationList(
        items=[_to_public(item) for item in payload.items],
        fallback=payload.fallback,
        model_version=payload.model_version,
    )


@router.get("/movies/{movie_id}/similar")
async def similar_movies(request: Request, movie_id: str, k: TopK = 10) -> RecommendationList:
    payload = await _ask_recommender(
        request, f"/similar/{quote(movie_id, safe='')}", k, SimilarMoviesResponse
    )
    if payload is None:
        return await _popular_from_catalog(request.app.state.db, k, similar_to=movie_id)
    return RecommendationList(
        items=[_to_public(item) for item in payload.items],
        fallback=False,
        model_version=payload.model_version,
    )
