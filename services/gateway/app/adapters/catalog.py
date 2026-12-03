"""Lectura del catálogo (PLAN.md §3.3, §5.3). Una sola clase sirve el crudo mientras se cura
y el limpio después: lo que cambia es la base, el tipo de los ids y el nombre del campo de
texto de las reseñas. Los valores sucios del crudo se interpretan con `dcicflix_shared.normalize`,
los mismos parsers del curator, y sobre el limpio son la identidad. Nunca se lee `user_email`."""

import re
from datetime import datetime
from typing import Literal

from bson import ObjectId
from pymongo import ASCENDING, DESCENDING
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.collation import Collation

from app.schemas import MovieSummary, Page, ReviewItem, UserSummary
from dcicflix_shared.contracts.documents import Awards, Imdb, Movie
from dcicflix_shared.normalize import (
    is_int,
    normalize_rated,
    normalize_title,
    parse_date,
    parse_imdb_rating,
    parse_rating,
    parse_runtime,
    parse_votes,
    parse_year,
    split_genres,
)

SortKey = Literal["title", "year", "rating"]

# `_id` desempata para que la paginación sea estable.
SORTS: dict[SortKey, list[tuple[str, int]]] = {
    "title": [("title", ASCENDING), ("_id", ASCENDING)],
    "year": [("year", DESCENDING), ("title", ASCENDING), ("_id", ASCENDING)],
    "rating": [("imdb.rating", DESCENDING), ("_id", ASCENDING)],
}
# Ordena sin distinguir mayúsculas ni acentos ("alien" antes que "Zorba") e ignorando los
# espacios: en el crudo hay títulos con espacios al inicio que, si no, irían todos primero.
TITLE_COLLATION = Collation(locale="en", strength=2, alternate="shifted", maxVariable="space")
LIST_PROJECTION = {"title": 1, "year": 1, "genres": 1, "poster": 1, "imdb.rating": 1}
UNTITLED = "(sin título)"
_HEX_ID = re.compile(r"[0-9a-f]{24}")


def _text(value: object) -> str | None:
    return value.strip() or None if isinstance(value, str) else None


def _names(value: object) -> list[str]:
    items = [value] if isinstance(value, str) else value
    if not isinstance(items, list):
        return []
    return [item.strip() for item in items if isinstance(item, str) and item.strip()]


def _count(value: object) -> int:
    return value if is_int(value) and value >= 0 else 0


def to_movie(doc: dict) -> Movie:
    imdb = doc.get("imdb") or {}
    awards = doc.get("awards") or {}
    title = doc.get("title")
    rated = doc.get("rated")
    released = doc.get("released")
    return Movie(
        id=str(doc["_id"]),
        title=normalize_title(title) or UNTITLED if isinstance(title, str) else UNTITLED,
        year=parse_year(doc.get("year")),
        runtime=parse_runtime(doc.get("runtime")),
        genres=split_genres(doc.get("genres")),
        directors=_names(doc.get("directors")),
        writers=_names(doc.get("writers")),
        cast=_names(doc.get("cast")),
        countries=_names(doc.get("countries")),
        languages=_names(doc.get("languages")),
        rated=normalize_rated(rated) if isinstance(rated, str) else None,
        plot=_text(doc.get("plot")),
        fullplot=_text(doc.get("fullplot")),
        poster=_text(doc.get("poster")),
        released=released if isinstance(released, datetime) else None,
        imdb=Imdb(
            rating=parse_imdb_rating(imdb.get("rating")),
            votes=parse_votes(imdb.get("votes")),
            id=imdb["id"] if is_int(imdb.get("id")) else None,
        ),
        awards=Awards(
            wins=_count(awards.get("wins")),
            nominations=_count(awards.get("nominations")),
            text=_text(awards.get("text")),
        ),
        merged_from=[str(movie_id) for movie_id in doc.get("merged_from") or []],
    )


def to_summary(doc: dict) -> MovieSummary:
    movie = to_movie(doc)
    return MovieSummary(
        id=movie.id,
        title=movie.title,
        year=movie.year,
        genres=movie.genres,
        poster=movie.poster,
        imdb_rating=movie.imdb.rating,
    )


class CatalogReader:
    def __init__(self, db: AsyncDatabase, *, raw: bool, cache_key: str) -> None:
        self._movies = db.movies
        self._reviews = db.reviews
        self._raw = raw
        # Cambia con la fuente y con la versión del catálogo: invalida las cachés solo.
        self.cache_key = cache_key

    def _movie_id(self, movie_id: str) -> ObjectId | str | None:
        if not _HEX_ID.fullmatch(movie_id):
            return None
        return ObjectId(movie_id) if self._raw else movie_id

    def _movie_filter(
        self, q: str | None, genre: str | None, year_from: int | None, year_to: int | None
    ) -> dict:
        query: dict = {}
        if q and q.strip():
            query["title"] = {"$regex": re.escape(q.strip()), "$options": "i"}
        if genre:
            # En el crudo los géneros pueden ser un string "Action, Drama": el patrón
            # sirve igual para un elemento de lista y para un string con separadores.
            query["genres"] = (
                {"$regex": rf"(^|[,/|]\s*){re.escape(genre)}\s*($|[,/|])"} if self._raw else genre
            )
        if year_from is not None or year_to is not None:
            # Los años que el crudo trae como string quedan fuera de este filtro.
            query["year"] = {
                **({"$gte": year_from} if year_from is not None else {}),
                **({"$lte": year_to} if year_to is not None else {}),
            }
        return query

    async def list_movies(
        self,
        *,
        q: str | None,
        genre: str | None,
        year_from: int | None,
        year_to: int | None,
        sort: SortKey,
        page: int,
        size: int,
    ) -> Page[MovieSummary]:
        query = self._movie_filter(q, genre, year_from, year_to)
        cursor = (
            self._movies.find(query, LIST_PROJECTION, collation=TITLE_COLLATION)
            .sort(SORTS[sort])
            .skip((page - 1) * size)
            .limit(size)
        )
        items = [to_summary(doc) async for doc in cursor]
        total = await self._movies.count_documents(query, collation=TITLE_COLLATION)
        return Page(items=items, page=page, size=size, total=total)

    async def list_genres(self) -> list[str]:
        values = await self._movies.distinct("genres")
        return sorted({genre for value in values for genre in split_genres(value)})

    async def get_movie(self, movie_id: str) -> Movie | None:
        """Un id de una copia fusionada devuelve la película canónica (con otro id): así
        un enlace abierto durante la curación no queda roto cuando termina."""
        key = self._movie_id(movie_id)
        if key is None:
            return None
        doc = await self._movies.find_one({"_id": key})
        if doc is None and not self._raw:
            doc = await self._movies.find_one({"merged_from": key})
        return to_movie(doc) if doc else None

    async def movie_reviews(
        self, movie_id: str, page: int, size: int, user_id: str | None = None
    ) -> Page[ReviewItem] | None:
        """None si la película no existe; sin reseñas, una página vacía."""
        key = self._movie_id(movie_id)
        if key is None or not await self._movies.find_one({"_id": key}, {"_id": 1}):
            return None
        query = {"movie_id": key} | ({"user_id": user_id} if user_id else {})
        return await self._review_page(query, page, size)

    async def user_reviews(self, user_id: str, page: int, size: int) -> Page[ReviewItem]:
        return await self._review_page({"user_id": user_id}, page, size)

    async def _review_page(self, query: dict, page: int, size: int) -> Page[ReviewItem]:
        # En el crudo las fechas de tipos raros ordenan después de las válidas.
        cursor = (
            self._reviews.find(query)
            .sort([("date", DESCENDING), ("_id", DESCENDING)])
            .skip((page - 1) * size)
            .limit(size)
        )
        items = [self._to_review(doc) async for doc in cursor]
        total = await self._reviews.count_documents(query)
        return Page(items=items, page=page, size=size, total=total)

    def _to_review(self, doc: dict) -> ReviewItem:
        raw_date = doc.get("date")
        if isinstance(raw_date, datetime):
            date = raw_date
        else:
            parsed = parse_date(raw_date)
            date = parsed.value if parsed else None
        if self._raw:
            rating = parse_rating(doc.get("rating"))
            rating_source = "original" if rating else None
            text = doc.get("comment") if isinstance(doc.get("comment"), str) else ""
            source, interaction_id = "seed", None
        else:
            rating, rating_source = doc.get("rating"), doc.get("rating_source")
            text = doc.get("text")
            source, interaction_id = doc["source"], doc.get("interaction_id")
        user_id = str(doc.get("user_id"))
        return ReviewItem(
            id=str(doc["_id"]),
            user_id=user_id,
            user_name=_text(doc.get("user_name")) or user_id,
            movie_id=str(doc["movie_id"]),
            rating=rating,
            rating_source=rating_source,
            text=text,
            date=date,
            source=source,
            interaction_id=interaction_id,
        )

    async def list_users(self) -> list[UserSummary]:
        cursor = await self._reviews.aggregate(
            [
                {"$match": {"user_id": {"$type": "string"}}},
                {
                    "$group": {
                        "_id": "$user_id",
                        "user_name": {"$first": "$user_name"},
                        "review_count": {"$sum": 1},
                    }
                },
                {"$sort": {"_id": ASCENDING}},
            ]
        )
        return [
            UserSummary(
                user_id=doc["_id"],
                user_name=_text(doc["user_name"]) or doc["_id"],
                review_count=doc["review_count"],
            )
            async for doc in cursor
        ]
