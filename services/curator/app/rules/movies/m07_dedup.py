"""Duplicados de películas (M07). Corre después de M01–M06: si no, `" The Matrix "` y
`"The Matrix"` no coinciden (PLAN.md §6.1, paso 3)."""

from collections.abc import Iterable, Sequence

from bson import ObjectId

from app.rules.base import Document, Fix, is_int
from app.rules.movies.m01_title import normalize_title
from dcicflix_shared.contracts.documents import YEAR_MAX, YEAR_MIN

_EMPTY = (None, "", [], {})


def _completeness(movie: Document) -> int:
    return sum(1 for value in movie.values() if value not in _EMPTY)


def _duplicate_keys(movie: Document) -> list[tuple]:
    # Ninguna clave alcanza sola: hay copias con el año en null (solo coincide imdb.id)
    # y copias con otro imdb.id (solo coinciden título, año y directores).
    keys: list[tuple] = []
    imdb_id = (movie.get("imdb") or {}).get("id")
    if is_int(imdb_id):
        keys.append(("imdb", imdb_id))
    title, year = movie.get("title"), movie.get("year")
    if isinstance(title, str) and is_int(year) and YEAR_MIN <= year <= YEAR_MAX:
        directors = tuple(movie.get("directors") or ())
        keys.append(("title", normalize_title(title).casefold(), year, directors))
    return keys


def canonical_ids(movies: Iterable[Document]) -> dict[ObjectId, ObjectId]:
    """Mapa id → id canónico de su grupo de duplicados. La canónica es la copia más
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


def detect(movie: Document, canonical: dict[ObjectId, ObjectId]) -> bool:
    return canonical[movie["_id"]] != movie["_id"]


def _missing(target: Document, sources: Sequence[Document], depth: int) -> dict:
    changes: dict = {}
    for name in sorted({name for source in sources for name in source} - {"_id"}):
        value = target.get(name)
        if value in _EMPTY:
            filled = next((s[name] for s in sources if s.get(name) not in _EMPTY), None)
            if filled is not None:
                changes[name] = filled
        elif isinstance(value, dict) and depth:
            nested = [s[name] for s in sources if isinstance(s.get(name), dict)]
            if inner := _missing(value, nested, depth - 1):
                changes[name] = {**value, **inner}
    return changes


def merge(canonical: Document, duplicates: Sequence[Document]) -> Fix:
    """Completa en la canónica los campos vacíos con el primer valor que traiga una copia
    (en orden de ObjectId). En los subdocumentos (`imdb`, `awards`, `tomatoes`) se
    completa campo por campo."""
    copies = sorted(duplicates, key=lambda movie: movie["_id"])
    changes = _missing(canonical, copies, depth=1)
    changes["merged_from"] = [copy["_id"] for copy in copies]
    return Fix("merged", changes)
