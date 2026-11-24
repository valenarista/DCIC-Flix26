from dataclasses import dataclass
from datetime import datetime

from pymongo.asynchronous.database import AsyncDatabase

from dcicflix_shared.contracts.documents import Movie, Review

# usr_0000 y "" agrupan votos anónimos heterogéneos en el dataset; excluirlos evita
# aprender un perfil único falso (recomendación del spike de datos).
ANONYMOUS_USER_IDS = frozenset({"", "usr_0000"})


@dataclass(slots=True)
class MovieRecord:
    movie_id: str
    title: str
    year: int | None
    poster: str | None
    genres: list[str]
    directors: list[str]
    cast: list[str]
    plot: str | None
    imdb_rating: float | None
    imdb_votes: int | None


@dataclass(slots=True)
class ReviewRecord:
    user_id: str
    movie_id: str
    rating: int
    date: datetime
    imputed: bool = False


@dataclass(slots=True)
class CatalogSnapshot:
    movies: list[MovieRecord]
    reviews: list[ReviewRecord]


def _normalize_doc_id(doc: dict) -> dict:
    if "id" not in doc and "_id" in doc:
        return {**doc, "id": str(doc["_id"])}
    return doc


async def load_clean_catalog(db: AsyncDatabase) -> CatalogSnapshot:
    """Lee dcicflix.movies y dcicflix.reviews validando contra shared/contracts."""
    movies: list[MovieRecord] = []
    async for raw in db.movies.find({}):
        movie = Movie.model_validate(_normalize_doc_id(raw))
        movies.append(
            MovieRecord(
                movie_id=movie.id,
                title=movie.title,
                year=movie.year,
                poster=movie.poster,
                genres=list(movie.genres),
                directors=list(movie.directors),
                cast=list(movie.cast),
                plot=movie.plot,
                imdb_rating=movie.imdb.rating,
                imdb_votes=movie.imdb.votes,
            )
        )

    return CatalogSnapshot(movies=movies, reviews=await _load_reviews(db, {}))


async def load_user_reviews(db: AsyncDatabase) -> list[ReviewRecord]:
    """Votos hechos desde la UI: los únicos que cambian después de la curación."""
    return await _load_reviews(db, {"source": "user"})


async def _load_reviews(db: AsyncDatabase, query: dict) -> list[ReviewRecord]:
    reviews: list[ReviewRecord] = []
    async for raw in db.reviews.find(query):
        review = Review.model_validate(_normalize_doc_id(raw))
        if review.rating is None or review.user_id.strip() in ANONYMOUS_USER_IDS:
            continue
        reviews.append(
            ReviewRecord(
                user_id=review.user_id.strip(),
                movie_id=review.movie_id,
                rating=review.rating,
                date=review.date,
                imputed=review.rating_source == "llm",
            )
        )
    return reviews
