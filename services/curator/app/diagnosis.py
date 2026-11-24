"""Diagnóstico del crudo (PLAN.md §6.1, paso 1): cuenta las anomalías por regla antes de
corregir nada. Es el "antes" de `audit_runs` y de acá salió la lista de reglas de §6.2.

Usa los detectores de `app.rules`, los mismos que vuelve a correr la validación final.
Recibe los documentos tal como los devuelve pymongo (ObjectId y datetime nativos), no el
JSON extendido del dataset."""

from collections import Counter
from collections.abc import Callable, Iterable
from datetime import datetime

from bson import ObjectId

from app.rules.base import Document
from app.rules.movies import (
    m01_title,
    m02_year,
    m03_runtime,
    m04_genres,
    m05_imdb_rating,
    m06_released,
    m07_dedup,
    m08_imdb_votes,
    m09_rated,
)
from app.rules.reviews import (
    r01_date,
    r02_movie_id,
    r03_orphan,
    r04_junk_comment,
    r05_duplicate_vote,
    r06_rating,
    r07_future_date,
    r08_user,
)

MOVIE_RULES = ("M01", "M02", "M03", "M04", "M05", "M06", "M07", "M08", "M09")
REVIEW_RULES = ("R01", "R02", "R03", "R04", "R05", "R06", "R07", "R08", "L01")

# Reglas de película que aplican a un documento aislado (todas menos M07).
MOVIE_DETECTORS: dict[str, Callable[[Document], bool]] = {
    "M01": m01_title.detect,
    "M02": m02_year.detect,
    "M03": m03_runtime.detect,
    "M04": m04_genres.detect,
    "M05": m05_imdb_rating.detect,
    "M06": m06_released.detect,
    "M08": m08_imdb_votes.detect,
    "M09": m09_rated.detect,
}


def movie_anomalies(movie: Document) -> set[str]:
    return {rule for rule, detect in MOVIE_DETECTORS.items() if detect(movie)}


def review_anomalies(review: Document, now: datetime) -> set[str]:
    """Reglas de reseña que no dependen del resto del dataset (todas menos R02, R03 y R05)."""
    detectors = {
        "R01": r01_date.detect(review),
        "R04": r04_junk_comment.detect(review),
        "R06": r06_rating.detect(review),
        "R07": r07_future_date.detect(review, now),
        "R08": r08_user.detect(review),
        "L01": review.get("rating") is None,
    }
    return {rule for rule, found in detectors.items() if found}


class Diagnosis:
    """Se arma con todas las películas y recibe las reseñas de a una, así el crudo de
    reseñas no se carga entero en memoria."""

    def __init__(self, movies: Iterable[Document], now: datetime) -> None:
        movies = list(movies)
        self._now = now
        self.counts: Counter[str] = Counter({rule: 0 for rule in MOVIE_RULES + REVIEW_RULES})
        for movie in movies:
            self.counts.update(movie_anomalies(movie))
        self._canonical = m07_dedup.canonical_ids(movies)
        self.counts["M07"] = sum(1 for movie in movies if m07_dedup.detect(movie, self._canonical))
        self._votes: set[tuple[str, ObjectId | None]] = set()
        self.movies = len(movies)
        self.reviews = 0

    def add_review(self, review: Document) -> None:
        self.reviews += 1
        found = review_anomalies(review, self._now)
        self.counts.update(found)
        if r03_orphan.detect(review, self._canonical):
            self.counts["R03"] += 1
            return
        if r02_movie_id.detect(review, self._canonical):
            self.counts["R02"] += 1
        if "R08" in found:
            return
        vote = r05_duplicate_vote.vote_key(review, self._canonical)
        if vote in self._votes:
            self.counts["R05"] += 1
        else:
            self._votes.add(vote)
