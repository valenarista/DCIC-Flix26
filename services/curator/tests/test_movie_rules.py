from datetime import UTC, datetime

import pytest
from tests.documents import load_raw, movie, oid

from app.diagnosis import movie_anomalies
from app.rules.base import Fix
from app.rules.movies import (
    m01_title,
    m02_year,
    m03_runtime,
    m04_genres,
    m05_imdb_rating,
    m07_dedup,
    m08_imdb_votes,
    m09_rated,
)

# Reglas de película con tratamiento por documento, en el orden del pipeline. M06 no tiene
# tratamiento (no aparece en el crudo) y M07 necesita el catálogo entero.
FIXERS = {
    "M01": m01_title,
    "M02": m02_year,
    "M03": m03_runtime,
    "M04": m04_genres,
    "M05": m05_imdb_rating,
    "M08": m08_imdb_votes,
    "M09": m09_rated,
}


def normalize(raw: dict) -> dict:
    fixed = dict(raw)
    for rule in FIXERS.values():
        if rule.detect(fixed):
            fixed |= rule.fix(fixed).changes
    return fixed


@pytest.mark.parametrize(
    ("title", "expected"),
    [("  Heat ", "Heat"), ("Heat  2", "Heat 2"), ("Amélie", "Amélie")],
)
def test_m01_normalizes_title(title, expected):
    assert m01_title.fix(movie(1, title=title)) == Fix("updated", {"title": expected})


@pytest.mark.parametrize(
    ("year", "expected"),
    [
        ("1995è", 1995),
        ("circa 1995", 1995),
        (-1995, 1995),
        ("1995è1998", 1995),
        (None, 1995),
        (1996, 1995),  # el estreno es anterior: vale el más antiguo
    ],
)
def test_m02_recovers_year(year, expected):
    assert m02_year.fix(movie(1, year=year)) == Fix("updated", {"year": expected})


def test_m02_prefers_the_older_valid_year():
    released_later = datetime(1997, 1, 1, tzinfo=UTC)
    assert m02_year.fix(movie(1, year="1995è", released=released_later)).changes == {"year": 1995}


@pytest.mark.parametrize("year", [None, "unknown", 3015, "0995"])
def test_m02_flags_movie_without_valid_year(year):
    assert m02_year.fix(movie(1, year=year, released=None)) == Fix(
        "flagged", {"year": None}, {"reason": "no_valid_year"}
    )


@pytest.mark.parametrize(
    ("runtime", "expected"),
    [
        ("95", 95),
        ("120 min", 120),
        ("1h 30m", 90),
        ("2h 5m", 125),
        (-95, 95),
        (0, None),
        ("unknown", None),
    ],
)
def test_m03_parses_runtime(runtime, expected):
    assert m03_runtime.fix(movie(1, runtime=runtime)) == Fix("updated", {"runtime": expected})


def test_m03_long_runtime_is_not_an_anomaly():
    assert not m03_runtime.detect(movie(1, runtime=705))


@pytest.mark.parametrize(
    ("genres", "expected"),
    [
        ("Comedy|Drama", ["Comedy", "Drama"]),
        ("Drama / Romance", ["Drama", "Romance"]),
        ("Comedy, Drama, Romance", ["Comedy", "Drama", "Romance"]),
        ([" Comedy ", " Drama "], ["Comedy", "Drama"]),
        (["Drama", ""], ["Drama"]),
    ],
)
def test_m04_splits_and_strips_genres(genres, expected):
    assert m04_genres.fix(movie(1, genres=genres)) == Fix("updated", {"genres": expected})


@pytest.mark.parametrize(
    ("rating", "expected"),
    [
        ("7.8", 7.8),
        ("7,8", 7.8),
        ("7", 7.0),
        (62.0, 6.2),
        (100.0, 10.0),
        (14.5, None),
        (-1.0, None),
        ("", None),
    ],
)
def test_m05_parses_imdb_rating(rating, expected):
    fixed = m05_imdb_rating.fix(movie(1, imdb={"rating": rating, "votes": 10, "id": 1}))
    assert fixed == Fix("updated", {"imdb": {"rating": expected, "votes": 10, "id": 1}})


@pytest.mark.parametrize(
    ("votes", "expected"), [("2,819", 2819), ("976", 976), ("", None), (-5, None)]
)
def test_m08_parses_imdb_votes(votes, expected):
    fixed = m08_imdb_votes.fix(movie(1, imdb={"rating": 7.0, "votes": votes, "id": 1}))
    assert fixed == Fix("updated", {"imdb": {"rating": 7.0, "votes": expected, "id": 1}})


@pytest.mark.parametrize(("rated", "expected"), [("Not Rated", "NOT RATED"), ("pg-13", "PG-13")])
def test_m09_uppercases_rated(rated, expected):
    assert m09_rated.fix(movie(1, rated=rated)) == Fix("updated", {"rated": expected})


def test_m07_duplicates_join_through_either_key():
    original = movie(1, imdb={"rating": 8.2, "votes": 450000, "id": 7})
    same_imdb_without_year = movie(2, year=None, imdb={"id": 7})
    same_title_other_imdb = movie(3, title=" heat", imdb={"id": 99})
    unrelated = movie(4, title="Heat", year=1986)

    canonical = m07_dedup.canonical_ids(
        [same_imdb_without_year, same_title_other_imdb, original, unrelated]
    )

    assert canonical == {oid(1): oid(1), oid(2): oid(1), oid(3): oid(1), oid(4): oid(4)}
    assert [m07_dedup.detect(m, canonical) for m in (original, same_imdb_without_year)] == [
        False,
        True,
    ]


def test_m07_most_complete_copy_wins_even_if_newer():
    sparse = movie(1, genres=[], rated=None)
    complete = movie(2)
    assert m07_dedup.canonical_ids([sparse, complete])[oid(1)] == oid(2)


def test_m07_merge_fills_missing_fields_from_the_copies():
    canonical = movie(1, rated=None, imdb={"rating": 8.2, "votes": None, "id": 7})
    older_copy = movie(2, rated="R", plot="A heist.", imdb={"votes": 450000, "id": 7})
    newer_copy = movie(3, rated="PG", plot="Another plot.", poster="https://p")

    fixed = m07_dedup.merge(canonical, [newer_copy, older_copy])

    assert fixed.action == "merged"
    assert fixed.changes == {
        "rated": "R",
        "plot": "A heist.",
        "poster": "https://p",
        "imdb": {"rating": 8.2, "votes": 450000, "id": 7},
        "merged_from": [oid(2), oid(3)],
    }


def test_movie_treatments_clear_the_detectors_on_the_course_dataset():
    """Cada tratamiento cubre todos los formatos del crudo: después de aplicarlos, solo
    quedan las películas que M02 marca por no tener ningún año recuperable."""
    leftovers = [movie_anomalies(normalize(raw)) for raw in load_raw("movies.json.gz")]

    assert [found for found in leftovers if found] == [{"M02"}] * 3
