"""Etapa 2 del chat RAG: retrieval combinado entre MongoDB y `recommender` (PLAN.md §8)."""

import asyncio
import logging
import re
from collections.abc import Sequence
from urllib.parse import quote

import httpx
from pydantic import BaseModel, ValidationError
from pymongo import DESCENDING
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import PyMongoError

from app.chat.prompts import CANONICAL_GENRES, fold_text
from app.chat.schemas import CandidateMovie, ChatIntent, RetrievalResult
from dcicflix_shared.contracts.recommender import (
    RecommendedItem,
    SearchResponse,
    SimilarMoviesResponse,
    UserRecommendationsResponse,
)
from dcicflix_shared.logging import correlation_id_var
from dcicflix_shared.middleware import REQUEST_ID_HEADER

MAX_CANDIDATES = 8
SEARCH_K = 25
SIMILAR_K = 8
USER_RECS_K = 15
MONGO_FILTER_LIMIT = 25
QUALITY_MIN_VOTES = 1_000
MAX_SIMILAR_SEEDS = 2

MOVIE_PROJECTION = {
    "title": 1,
    "year": 1,
    "genres": 1,
    "directors": 1,
    "writers": 1,
    "cast": 1,
    "plot": 1,
    "fullplot": 1,
    "poster": 1,
    "runtime": 1,
    "imdb": 1,
    "awards.text": 1,
}

logger = logging.getLogger(__name__)


def doc_to_candidate(
    doc: dict, *, reason: str | None = None, pinned: bool = False, related: bool = False
) -> CandidateMovie:
    imdb = doc.get("imdb") or {}
    awards = doc.get("awards") or {}
    return CandidateMovie(
        id=str(doc["_id"]),
        title=doc["title"],
        year=doc.get("year"),
        genres=list(doc.get("genres") or []),
        directors=list(doc.get("directors") or []),
        writers=list(doc.get("writers") or []),
        cast=list(doc.get("cast") or []),
        plot=doc.get("plot"),
        fullplot=doc.get("fullplot"),
        poster=doc.get("poster"),
        runtime=doc.get("runtime"),
        imdb_rating=imdb.get("rating"),
        imdb_votes=imdb.get("votes"),
        awards_text=awards.get("text"),
        reason=reason,
        pinned=pinned,
        related=related,
    )


def _has_strict_filters(intent: ChatIntent) -> bool:
    return bool(
        intent.genres
        or intent.year_from is not None
        or intent.year_to is not None
        or intent.people
    )


def _matches_constraints(doc: dict, intent: ChatIntent) -> bool:
    year = doc.get("year")
    if intent.year_from is not None and (year is None or year < intent.year_from):
        return False
    if intent.year_to is not None and (year is None or year > intent.year_to):
        return False
    if intent.genres:
        doc_genres = set(doc.get("genres") or [])
        if not (doc_genres & set(intent.genres)):
            return False
    if intent.people:
        names = [fold_text(n) for n in (doc.get("directors") or []) + (doc.get("cast") or [])]
        requested = [fold_text(person) for person in intent.people]
        if not any(req in name for req in requested for name in names):
            return False
    return True


def _quality_bonus(doc: dict) -> float:
    imdb = doc.get("imdb") or {}
    rating = imdb.get("rating")
    votes = imdb.get("votes") or 0
    bonus = (float(rating) / 10.0) if rating is not None else 0.0
    if votes >= QUALITY_MIN_VOTES:
        bonus += 0.5
    return bonus


class ChatRetriever:
    def __init__(self, db: AsyncDatabase, recommender: httpx.AsyncClient) -> None:
        self._db = db
        self._recommender = recommender
        self._genres_cache: set[str] | None = None

    async def catalog_genres(self) -> set[str]:
        if self._genres_cache is not None:
            return self._genres_cache
        try:
            values = await self._db.movies.distinct("genres")
        except PyMongoError:
            return set(CANONICAL_GENRES)
        found = {genre for genre in values if isinstance(genre, str) and genre}
        if found:
            self._genres_cache = found
            return found
        return set(CANONICAL_GENRES)

    async def retrieve(self, intent: ChatIntent, user_id: str | None) -> RetrievalResult:
        mentioned_docs, missing_titles = await self._resolve_mentioned_titles(intent)
        if (
            intent.intent in ("compare", "info")
            and mentioned_docs
            and not _has_strict_filters(intent)
        ):
            # En comparaciones o preguntas directas por títulos existentes, evitar relleno
            # que distraiga al modelo de 3B.
            candidates = [doc_to_candidate(doc, pinned=True) for doc in mentioned_docs]
            return RetrievalResult(
                candidates=candidates[:MAX_CANDIDATES], missing_titles=missing_titles
            )

        similar_seeds = (
            [str(doc["_id"]) for doc in mentioned_docs[:MAX_SIMILAR_SEEDS]]
            if intent.intent in ("recommend", "similar")
            else []
        )

        mongo_task = self._query_mongo_filtered(intent)
        search_task = self._search_recommender(intent)
        similar_task = self._fetch_similar(similar_seeds)
        user_task = (
            self._fetch_user_recommendations(user_id)
            if user_id and intent.intent in ("recommend", "similar")
            else self._no_user_recs()
        )
        (
            mongo_docs,
            (search_items, search_degraded),
            (similar_items, similar_degraded),
            (user_items, user_degraded),
        ) = await asyncio.gather(mongo_task, search_task, similar_task, user_task)

        degraded = search_degraded or similar_degraded or user_degraded
        fallback_docs: list[dict] = []
        if search_degraded and intent.search_query:
            fallback_docs = await self._mongo_keyword_fallback(intent)

        docs_by_id: dict[str, dict] = {}
        for doc in [*mentioned_docs, *mongo_docs, *fallback_docs]:
            docs_by_id[str(doc["_id"])] = doc

        ids_to_hydrate = {
            item.movie_id
            for item in [*search_items, *similar_items, *user_items]
            if item.movie_id not in docs_by_id
        }
        if ids_to_hydrate:
            hydrated = await self._hydrate_movies(list(ids_to_hydrate))
            for doc in hydrated:
                docs_by_id[str(doc["_id"])] = doc

        candidates = self._merge_and_rank(
            intent=intent,
            mentioned_docs=mentioned_docs,
            mongo_docs=mongo_docs,
            fallback_docs=fallback_docs,
            search_items=search_items,
            similar_items=similar_items,
            user_items=user_items,
            docs_by_id=docs_by_id,
        )
        return RetrievalResult(
            candidates=candidates, missing_titles=missing_titles, degraded=degraded
        )

    async def _no_user_recs(self) -> tuple[list[RecommendedItem], bool]:
        return [], False

    async def _recommender_get[T: BaseModel](
        self, path: str, params: dict[str, object], response_model: type[T]
    ) -> tuple[T | None, bool]:
        headers = {REQUEST_ID_HEADER: correlation_id_var.get() or ""}
        try:
            response = await self._recommender.get(path, params=params, headers=headers)
        except httpx.HTTPError as exc:
            logger.warning("recommender unreachable on %s (%s)", path, type(exc).__name__)
            return None, True
        if response.status_code == 404:
            return None, False
        if response.status_code != 200:
            logger.warning("recommender answered %d on %s", response.status_code, path)
            return None, True
        try:
            return response_model.model_validate_json(response.content), False
        except ValidationError:
            logger.warning("recommender returned invalid payload on %s", path)
            return None, True

    async def _resolve_mentioned_titles(self, intent: ChatIntent) -> tuple[list[dict], list[str]]:
        if not intent.mentioned_titles:
            return [], []
        found: list[dict] = []
        seen: set[str] = set()
        missing: list[str] = []
        for title in intent.mentioned_titles:
            doc = await self._find_movie_by_title(title)
            if doc is None:
                missing.append(title)
                continue
            movie_id = str(doc["_id"])
            if movie_id not in seen:
                seen.add(movie_id)
                found.append(doc)
        return found, missing

    async def _find_movie_by_title(self, title: str) -> dict | None:
        escaped = re.escape(title.strip())
        exact = await (
            self._db.movies.find(
                {"title": {"$regex": f"^{escaped}$", "$options": "i"}}, MOVIE_PROJECTION
            )
            .sort([("imdb.votes", DESCENDING), ("imdb.rating", DESCENDING)])
            .limit(1)
            .to_list(length=1)
        )
        if exact:
            return exact[0]
        partial = await (
            self._db.movies.find({"title": {"$regex": escaped, "$options": "i"}}, MOVIE_PROJECTION)
            .sort([("imdb.votes", DESCENDING), ("imdb.rating", DESCENDING)])
            .limit(1)
            .to_list(length=1)
        )
        return partial[0] if partial else None

    def _build_mongo_filter(self, intent: ChatIntent, *, require_all_genres: bool) -> dict:
        query: dict = {}
        if intent.genres:
            if require_all_genres and len(intent.genres) > 1:
                query["genres"] = {"$all": intent.genres}
            elif len(intent.genres) == 1:
                query["genres"] = intent.genres[0]
            else:
                query["genres"] = {"$in": intent.genres}
        if intent.year_from is not None or intent.year_to is not None:
            year_filter: dict[str, int] = {}
            if intent.year_from is not None:
                year_filter["$gte"] = intent.year_from
            if intent.year_to is not None:
                year_filter["$lte"] = intent.year_to
            query["year"] = year_filter
        if intent.people:
            patterns = [{"$regex": re.escape(name), "$options": "i"} for name in intent.people]
            query["$or"] = [
                *({"directors": pattern} for pattern in patterns),
                *({"cast": pattern} for pattern in patterns),
            ]
        return query

    async def _query_mongo_filtered(self, intent: ChatIntent) -> list[dict]:
        if not _has_strict_filters(intent):
            return []
        base = self._build_mongo_filter(intent, require_all_genres=True)
        docs = await self._find_sorted(
            {**base, "imdb.votes": {"$gte": QUALITY_MIN_VOTES}}, MONGO_FILTER_LIMIT
        )
        if len(docs) < MAX_CANDIDATES:
            docs = self._extend_unique(docs, await self._find_sorted(base, MONGO_FILTER_LIMIT))
        if len(docs) < MAX_CANDIDATES and len(intent.genres) > 1:
            relaxed = self._build_mongo_filter(intent, require_all_genres=False)
            docs = self._extend_unique(docs, await self._find_sorted(relaxed, MONGO_FILTER_LIMIT))
        return docs[:MONGO_FILTER_LIMIT]

    async def _mongo_keyword_fallback(self, intent: ChatIntent) -> list[dict]:
        """Fallback en Mongo cuando `recommender /search` no está disponible."""
        words = re.findall(r"[a-zA-Z0-9]{3,}", intent.search_query)[:5]
        if not words:
            return []
        pattern = "|".join(re.escape(word) for word in words)
        keyword_or = [
            {"title": {"$regex": pattern, "$options": "i"}},
            {"plot": {"$regex": pattern, "$options": "i"}},
        ]
        base = self._build_mongo_filter(intent, require_all_genres=False)
        query = {"$and": [base, {"$or": keyword_or}]} if base else {"$or": keyword_or}
        return await self._find_sorted(query, MONGO_FILTER_LIMIT)

    async def _find_sorted(self, query: dict, limit: int) -> list[dict]:
        cursor = (
            self._db.movies.find(query, MOVIE_PROJECTION)
            .sort([("imdb.rating", DESCENDING), ("imdb.votes", DESCENDING)])
            .limit(limit)
        )
        return await cursor.to_list(length=limit)

    async def _hydrate_movies(self, movie_ids: Sequence[str]) -> list[dict]:
        cursor = self._db.movies.find({"_id": {"$in": list(movie_ids)}}, MOVIE_PROJECTION)
        return await cursor.to_list(length=len(movie_ids))

    @staticmethod
    def _extend_unique(base: list[dict], extra: list[dict]) -> list[dict]:
        seen = {str(doc["_id"]) for doc in base}
        merged = list(base)
        for doc in extra:
            movie_id = str(doc["_id"])
            if movie_id not in seen:
                seen.add(movie_id)
                merged.append(doc)
        return merged

    async def _search_recommender(self, intent: ChatIntent) -> tuple[list[RecommendedItem], bool]:
        parts = [intent.search_query, *intent.genres, *intent.people]
        query = " ".join(part for part in parts if part).strip()
        if not query:
            return [], False
        payload, degraded = await self._recommender_get(
            "/search", {"q": query, "k": SEARCH_K}, SearchResponse
        )
        return (payload.items if payload else []), degraded

    async def _fetch_similar(self, seed_ids: Sequence[str]) -> tuple[list[RecommendedItem], bool]:
        if not seed_ids:
            return [], False
        results = await asyncio.gather(
            *(
                self._recommender_get(
                    f"/similar/{quote(movie_id, safe='')}",
                    {"k": SIMILAR_K},
                    SimilarMoviesResponse,
                )
                for movie_id in seed_ids
            )
        )
        items: list[RecommendedItem] = []
        degraded = False
        for payload, failed in results:
            degraded = degraded or failed
            if payload:
                items.extend(payload.items)
        return items, degraded

    async def _fetch_user_recommendations(self, user_id: str) -> tuple[list[RecommendedItem], bool]:
        payload, degraded = await self._recommender_get(
            f"/recommendations/users/{quote(user_id, safe='')}",
            {"k": USER_RECS_K},
            UserRecommendationsResponse,
        )
        return (payload.items if payload else []), degraded

    def _merge_and_rank(
        self,
        *,
        intent: ChatIntent,
        mentioned_docs: Sequence[dict],
        mongo_docs: Sequence[dict],
        fallback_docs: Sequence[dict],
        search_items: Sequence[RecommendedItem],
        similar_items: Sequence[RecommendedItem],
        user_items: Sequence[RecommendedItem],
        docs_by_id: dict[str, dict],
    ) -> list[CandidateMovie]:
        strict = _has_strict_filters(intent)
        seed_ids = {str(doc["_id"]) for doc in mentioned_docs}
        exclude_seeds = intent.intent == "similar"
        requested_genres = set(intent.genres)

        scores: dict[str, float] = {}
        reasons: dict[str, str] = {}
        mongo_ids = {str(doc["_id"]) for doc in mongo_docs}

        def add_score(movie_id: str, delta: float, reason: str | None = None) -> None:
            if exclude_seeds and movie_id in seed_ids:
                return
            doc = docs_by_id.get(movie_id)
            if doc is None:
                return
            if strict and not _matches_constraints(doc, intent):
                return
            scores[movie_id] = scores.get(movie_id, 0.0) + delta
            if reason and movie_id not in reasons:
                reasons[movie_id] = reason

        for item in search_items:
            bonus = 1.5 if item.movie_id in mongo_ids else 0.0
            add_score(item.movie_id, 3.0 + 2.0 * item.score + bonus)

        for item in similar_items:
            add_score(item.movie_id, 3.5 + 1.5 * item.score, item.reason)

        for doc in mongo_docs:
            movie_id = str(doc["_id"])
            has_all = requested_genres and requested_genres.issubset(doc.get("genres") or [])
            add_score(movie_id, 2.5 + _quality_bonus(doc) + (0.8 if has_all else 0.0))

        for doc in fallback_docs:
            add_score(str(doc["_id"]), 2.2 + _quality_bonus(doc))

        for item in user_items:
            add_score(item.movie_id, 2.2 + item.score, item.reason)

        ordered_ids = sorted(
            scores,
            key=lambda mid: (
                -scores[mid],
                -((docs_by_id[mid].get("imdb") or {}).get("rating") or 0.0),
                mid,
            ),
        )

        result: list[CandidateMovie] = []
        included: set[str] = set()
        if intent.intent in ("compare", "info"):
            for doc in mentioned_docs:
                mid = str(doc["_id"])
                included.add(mid)
                result.append(doc_to_candidate(doc, pinned=True))

        for mid in ordered_ids:
            if len(result) >= MAX_CANDIDATES:
                break
            if mid in included:
                continue
            included.add(mid)
            result.append(
                doc_to_candidate(
                    docs_by_id[mid],
                    reason=reasons.get(mid),
                    related=intent.intent in ("compare", "info"),
                )
            )
        return result[:MAX_CANDIDATES]
