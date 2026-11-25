from datetime import UTC, datetime

import pytest

from dcicflix_shared.normalize import (
    ParsedDate,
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


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (1994, 1994),
        ("1994", 1994),
        ("2015è", 2015),
        ("circa 2013", 2013),
        ("2006è2012", 2006),
        (-1994, 1994),
        (1700, None),
        ("sin año", None),
        (None, None),
        (True, None),
    ],
)
def test_parse_year(value, expected):
    assert parse_year(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (95, 95),
        ("95", 95),
        ("120 min", 120),
        ("1h 30m", 90),
        (-95, 95),
        (0, None),
        ("largo", None),
        (None, None),
    ],
)
def test_parse_runtime(value, expected):
    assert parse_runtime(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (["Action", "Drama"], ["Action", "Drama"]),
        ("Action, Drama", ["Action", "Drama"]),
        ("Action/Drama|Short", ["Action", "Drama", "Short"]),
        ([" Action ", ""], ["Action"]),
        (None, []),
        (42, []),
    ],
)
def test_split_genres(value, expected):
    assert split_genres(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (7.2, 7.2),
        (8, 8.0),
        ("7,8", 7.8),
        ("7.2", 7.2),
        (62, 6.2),
        (14.5, None),
        ("", None),
        (-1, None),
        (True, None),
    ],
)
def test_parse_imdb_rating(value, expected):
    assert parse_imdb_rating(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [(316, 316), ("1,234", 1234), ("  55 ", 55), (-3, None), ("muchos", None), (None, None)],
)
def test_parse_votes(value, expected):
    assert parse_votes(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [(4, 4), ("4", 4), (" 3 ", 3), (0, None), (6, None), (100, None), ("diez", None), (None, None)],
)
def test_parse_rating(value, expected):
    assert parse_rating(value) == expected


def test_title_and_rated_are_trimmed():
    assert normalize_title("   10  Cent   Pistol ") == "10 Cent Pistol"
    assert normalize_rated(" pg-13 ") == "PG-13"


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (1707057516000, ParsedDate(datetime(2024, 2, 4, 14, 38, 36, tzinfo=UTC), "epoch_ms")),
        ("2024-09-16", ParsedDate(datetime(2024, 9, 16, tzinfo=UTC), "iso")),
        ("16/08/2026", ParsedDate(datetime(2026, 8, 16, tzinfo=UTC), "dd/mm/yyyy")),
        ("05/05/2024", ParsedDate(datetime(2024, 5, 5, tzinfo=UTC), "dd/mm/yyyy")),
        ("06/04/2024", ParsedDate(datetime(2024, 4, 6, tzinfo=UTC), "dd/mm/yyyy", ambiguous=True)),
        ("circa 2013", ParsedDate(datetime(2013, 7, 1, tzinfo=UTC), "circa")),
    ],
)
def test_parse_date(value, expected):
    assert parse_date(value) == expected


@pytest.mark.parametrize(
    "value", ["yesterday", "31/02/2024", "2024-13-45", "", None, 1e30, 10**30, True]
)
def test_unparseable_dates_are_none(value):
    assert parse_date(value) is None
