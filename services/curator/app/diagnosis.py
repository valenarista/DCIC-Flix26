"""Diagnóstico del crudo (PLAN.md §6.1, paso 1): cuenta las anomalías por regla antes de
corregir nada. Es el "antes" de `audit_runs` y de acá salió la lista de reglas de §6.2.

Los detectores reciben los documentos tal como los devuelve pymongo (ObjectId y datetime
nativos), no el JSON extendido del dataset."""

import re
import unicodedata
from collections import Counter
from collections.abc import Iterable, Mapping
from datetime import datetime
from typing import Any

from bson import ObjectId

from dcicflix_shared.contracts.documents import YEAR_MAX, YEAR_MIN

MOVIE_RULES = ("M01", "M02", "M03", "M04", "M05", "M06", "M07", "M08", "M09")
REVIEW_RULES = ("R01", "R02", "R03", "R04", "R05", "R06", "R07", "R08", "L01")

# Valores de relleno del dataset. Textos cortos con opinión ("ok", "good") no entran:
# decidir si son spam es tarea del juez L02, no de una lista.
JUNK_COMMENTS = frozenset(
    {
        "...",
        "???",
        "1234",
        "asdf",
        "asdfghjkl",
        "idk",
        "movie",
        "n/a",
        "no comment",
        "none",
        "test",
    }
)

Document = Mapping[str, Any]

_HEX_ID = re.compile(r"[0-9a-fA-F]{24}")
# El enunciado define el universo de usuarios: usr_0001 a usr_2000. El crudo trae además
# "Anonymous" con user_id vacío y con usr_0000, que quedan afuera.
_USER_ID = re.compile(r"usr_(\d{4})")
USERS = range(1, 2001)


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def normalize_title(title: str) -> str:
    return " ".join(unicodedata.normalize("NFC", title).split())


def is_junk_comment(text: object) -> bool:
    if not isinstance(text, str):
        return True
    folded = text.strip().casefold()
    return (
        folded in JUNK_COMMENTS
        or not any(char.isalnum() for char in folded)
        or len(set(folded)) == 1
    )


def is_known_user(user_id: object) -> bool:
    match = _USER_ID.fullmatch(user_id) if isinstance(user_id, str) else None
    return match is not None and int(match.group(1)) in USERS


def movie_anomalies(movie: Document) -> set[str]:
    """Reglas de película que aplican a un documento aislado (todas menos M07)."""
    found = set()
    title = movie.get("title")
    if not isinstance(title, str) or title != normalize_title(title):
        found.add("M01")
    year = movie.get("year")
    released = movie.get("released")
    # Un año null también es anomalía: sample_mflix trae año en todas las películas. Si el
    # estreno es anterior al año, vale el más antiguo (decisión del equipo, PLAN.md §6.2).
    if not (_is_int(year) and YEAR_MIN <= year <= YEAR_MAX) or (
        isinstance(released, datetime) and released.year < year
    ):
        found.add("M02")
    runtime = movie.get("runtime")
    if runtime is not None and not (_is_int(runtime) and runtime > 0):
        found.add("M03")
    genres = movie.get("genres")
    if genres is not None and not (
        isinstance(genres, list)
        and all(isinstance(genre, str) and genre and genre == genre.strip() for genre in genres)
    ):
        found.add("M04")
    imdb = movie.get("imdb") or {}
    rating = imdb.get("rating")
    if rating is not None and not (_is_number(rating) and 0 <= rating <= 10):
        found.add("M05")
    if released is not None and not isinstance(released, datetime):
        found.add("M06")
    votes = imdb.get("votes")
    if votes is not None and not (_is_int(votes) and votes >= 0):
        found.add("M08")
    rated = movie.get("rated")
    if isinstance(rated, str) and rated != rated.strip().upper():
        found.add("M09")
    return found


def review_anomalies(review: Document, now: datetime) -> set[str]:
    """Reglas de reseña que no dependen del resto del dataset (todas menos R02, R03 y R05)."""
    found = set()
    date = review.get("date")
    if not isinstance(date, datetime):
        found.add("R01")
    elif date > now:
        found.add("R07")
    if is_junk_comment(review.get("comment")):
        found.add("R04")
    rating = review.get("rating")
    if rating is None:
        found.add("L01")
    elif not (_is_int(rating) and 1 <= rating <= 5):
        found.add("R06")
    if not is_known_user(review.get("user_id")):
        found.add("R08")
    return found


def _completeness(movie: Document) -> int:
    return sum(1 for value in movie.values() if value not in (None, "", [], {}))


def _duplicate_keys(movie: Document) -> list[tuple]:
    # Ninguna clave alcanza sola: hay copias con el año en null (solo coincide imdb.id)
    # y copias con otro imdb.id (solo coinciden título, año y directores).
    keys: list[tuple] = []
    imdb_id = (movie.get("imdb") or {}).get("id")
    if _is_int(imdb_id):
        keys.append(("imdb", imdb_id))
    title, year = movie.get("title"), movie.get("year")
    if isinstance(title, str) and _is_int(year) and YEAR_MIN <= year <= YEAR_MAX:
        directors = tuple(movie.get("directors") or ())
        keys.append(("title", normalize_title(title).casefold(), year, directors))
    return keys


def canonical_ids(movies: Iterable[Document]) -> dict[ObjectId, ObjectId]:
    """Mapa id → id canónico de su grupo de duplicados (M07). La canónica es la copia más
    completa; ante un empate, la de ObjectId menor (la original de mflix)."""
    movies = list(movies)
    parent = {movie["_id"]: movie["_id"] for movie in movies}

    def find(movie_id: ObjectId) -> ObjectId:
        while parent[movie_id] != movie_id:
            parent[movie_id] = parent[parent[movie_id]]
            movie_id = parent[movie_id]
        return movie_id

    first_with_key: dict[tuple, ObjectId] = {}
    for movie in movies:
        for key in _duplicate_keys(movie):
            other = first_with_key.setdefault(key, movie["_id"])
            parent[find(movie["_id"])] = find(other)

    groups: dict[ObjectId, list[Document]] = {}
    for movie in movies:
        groups.setdefault(find(movie["_id"]), []).append(movie)
    canonical = {}
    for members in groups.values():
        best = min(members, key=lambda movie: (-_completeness(movie), movie["_id"]))
        for movie in members:
            canonical[movie["_id"]] = best["_id"]
    return canonical


def _as_object_id(value: object) -> ObjectId | None:
    if isinstance(value, ObjectId):
        return value
    if isinstance(value, str) and _HEX_ID.fullmatch(value.strip()):
        return ObjectId(value.strip())
    return None


class Diagnosis:
    """Se arma con todas las películas y recibe las reseñas de a una, así el crudo de
    reseñas no se carga entero en memoria."""

    def __init__(self, movies: Iterable[Document], now: datetime) -> None:
        movies = list(movies)
        self._now = now
        self.counts: Counter[str] = Counter({rule: 0 for rule in MOVIE_RULES + REVIEW_RULES})
        for movie in movies:
            self.counts.update(movie_anomalies(movie))
        self._canonical = canonical_ids(movies)
        self.counts["M07"] = sum(1 for key, value in self._canonical.items() if key != value)
        self._votes: set[tuple[str, ObjectId]] = set()
        self.movies = len(movies)
        self.reviews = 0

    def add_review(self, review: Document) -> None:
        self.reviews += 1
        found = review_anomalies(review, self._now)
        self.counts.update(found)
        raw_id = review.get("movie_id")
        movie_id = _as_object_id(raw_id)
        canonical = self._canonical.get(movie_id) if movie_id is not None else None
        if canonical is None:
            self.counts["R03"] += 1
            return
        if not isinstance(raw_id, ObjectId) or canonical != movie_id:
            self.counts["R02"] += 1
        if "R08" in found:
            return
        # R05 se cuenta después del remapeo: dos votos a dos copias de la misma película
        # recién chocan ahí (PLAN.md §6.1, paso 7).
        vote = (review["user_id"], canonical)
        if vote in self._votes:
            self.counts["R05"] += 1
        else:
            self._votes.add(vote)
