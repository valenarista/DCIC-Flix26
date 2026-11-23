import gzip
from datetime import UTC, datetime
from pathlib import Path

import pytest
from bson import ObjectId, json_util
from bson.json_util import JSONOptions

from app.diagnosis import (
    Diagnosis,
    canonical_ids,
    is_junk_comment,
    movie_anomalies,
    review_anomalies,
)

NOW = datetime(2026, 11, 23, tzinfo=UTC)
DATASET = Path(__file__).resolve().parents[3] / "dataset"
# Igual que el cliente de shared/mongo.py, que devuelve fechas con zona horaria.
MONGO_LIKE = JSONOptions(tz_aware=True, tzinfo=UTC)


def oid(n: int) -> ObjectId:
    return ObjectId(f"{n:024x}")


def movie(n: int, **fields: object) -> dict:
    return {
        "_id": oid(n),
        "title": "Heat",
        "year": 1995,
        "runtime": 170,
        "genres": ["Action", "Crime"],
        "directors": ["Michael Mann"],
        "imdb": {"rating": 8.2, "votes": 450000, "id": 113277 + n},
        "released": datetime(1995, 12, 15, tzinfo=UTC),
        "rated": "R",
    } | fields


def review(movie_id: ObjectId, **fields: object) -> dict:
    return {
        "_id": ObjectId(),
        "movie_id": movie_id,
        "user_id": "usr_0001",
        "rating": 4,
        "comment": "Tense and beautifully shot.",
        "date": datetime(2025, 3, 1, tzinfo=UTC),
    } | fields


def test_clean_movie_has_no_anomalies():
    assert movie_anomalies(movie(1)) == set()


@pytest.mark.parametrize(
    ("fields", "rule"),
    [
        ({"title": "  Heat "}, "M01"),
        ({"title": "Heat  2"}, "M01"),
        ({"year": "2010è"}, "M02"),
        ({"year": "circa 2013"}, "M02"),
        ({"year": -2004}, "M02"),
        ({"year": None}, "M02"),
        ({"year": None, "released": None}, "M02"),
        ({"year": 1996}, "M02"),
        ({"runtime": "1h 30m"}, "M03"),
        ({"runtime": "95"}, "M03"),
        ({"runtime": -94}, "M03"),
        ({"genres": "Comedy|Drama"}, "M04"),
        ({"genres": ["Drama", " Romance"]}, "M04"),
        ({"imdb": {"rating": "7,8", "votes": 10, "id": 1}}, "M05"),
        ({"imdb": {"rating": 62.0, "votes": 10, "id": 1}}, "M05"),
        ({"imdb": {"rating": -1.0, "votes": 10, "id": 1}}, "M05"),
        ({"released": "03/12/1999"}, "M06"),
        ({"imdb": {"rating": 7.0, "votes": "2,819", "id": 1}}, "M08"),
        ({"imdb": {"rating": 7.0, "votes": "", "id": 1}}, "M08"),
        ({"rated": "Not Rated"}, "M09"),
    ],
)
def test_movie_anomaly_is_detected(fields, rule):
    assert movie_anomalies(movie(1, **fields)) == {rule}


def test_missing_optional_movie_fields_are_not_anomalies():
    assert movie_anomalies(movie(1, runtime=None, rated=None, released=None, imdb={})) == set()


def test_release_after_year_is_not_an_anomaly():
    assert movie_anomalies(movie(1, year=1994)) == set()


def test_clean_review_has_no_anomalies():
    assert review_anomalies(review(oid(1)), NOW) == set()


@pytest.mark.parametrize(
    ("fields", "rule"),
    [
        ({"date": "06/04/2024"}, "R01"),
        ({"date": "yesterday"}, "R01"),
        ({"date": 1707057516000}, "R01"),
        ({"comment": "..."}, "R04"),
        ({"comment": "   "}, "R04"),
        ({"comment": "N/A"}, "R04"),
        ({"rating": "4"}, "R06"),
        ({"rating": 999}, "R06"),
        ({"rating": 0}, "R06"),
        ({"date": datetime(2027, 1, 8, tzinfo=UTC)}, "R07"),
        ({"user_id": ""}, "R08"),
        ({"user_id": "usr_0000"}, "R08"),
        ({"user_id": "usr_2001"}, "R08"),
        ({"user_id": "Anonymous"}, "R08"),
        ({"rating": None}, "L01"),
    ],
)
def test_review_anomaly_is_detected(fields, rule):
    assert review_anomalies(review(oid(1), **fields), NOW) == {rule}


@pytest.mark.parametrize("text", ["ok", "good", "Meh, too long.", "10/10"])
def test_short_opinions_are_not_junk(text):
    assert not is_junk_comment(text)


@pytest.mark.parametrize("text", ["", "aaaa", "!!!", "asdfghjkl", None])
def test_junk_comments(text):
    assert is_junk_comment(text)


def test_duplicates_join_through_either_key():
    original = movie(1, imdb={"rating": 8.2, "votes": 450000, "id": 7})
    same_imdb_without_year = movie(2, year=None, imdb={"id": 7})
    same_title_other_imdb = movie(3, title=" heat", imdb={"id": 99})
    unrelated = movie(4, title="Heat", year=1986)

    canonical = canonical_ids([same_imdb_without_year, same_title_other_imdb, original, unrelated])

    assert canonical == {oid(1): oid(1), oid(2): oid(1), oid(3): oid(1), oid(4): oid(4)}


def test_most_complete_copy_wins_even_if_newer():
    sparse = movie(1, genres=[], rated=None)
    complete = movie(2)
    assert canonical_ids([sparse, complete])[oid(1)] == oid(2)


def test_cross_document_review_rules():
    diagnosis = Diagnosis([movie(1), movie(2, title="Heat ")], NOW)
    diagnosis.add_review(review(oid(1)))
    diagnosis.add_review(review(oid(2)))  # R02 + R05: la misma película vía la copia
    diagnosis.add_review(review(str(oid(1)), user_id="usr_0002"))  # R02 por tipo
    diagnosis.add_review(review(oid(9)))  # R03
    diagnosis.add_review(review(oid(1), user_id=""))  # R08, no cuenta como duplicado

    counts = diagnosis.counts
    assert (counts["M07"], counts["R02"], counts["R03"], counts["R05"], counts["R08"]) == (
        1,
        2,
        1,
        1,
        1,
    )
    assert diagnosis.reviews == 5


def load_raw(name: str) -> list[dict]:
    with gzip.open(DATASET / name, "rt", encoding="utf-8") as lines:
        return [json_util.loads(line, json_options=MONGO_LIKE) for line in lines if line.strip()]


def test_diagnosis_of_the_course_dataset():
    """Fija el "antes" del dataset de la cátedra: si cambia un detector, cambia esta tabla
    y hay que revisar PLAN.md §6.2."""
    diagnosis = Diagnosis(load_raw("movies.json.gz"), NOW)
    for raw_review in load_raw("reviews.json.gz"):
        diagnosis.add_review(raw_review)

    assert (diagnosis.movies, diagnosis.reviews) == (19842, 61488)
    assert dict(diagnosis.counts) == {
        "M01": 417,
        "M02": 527,
        "M03": 333,
        "M04": 619,
        "M05": 403,
        "M06": 0,
        "M07": 701,
        "M08": 424,
        "M09": 3,
        "R01": 910,
        "R02": 2330,
        "R03": 350,
        "R04": 1310,
        "R05": 473,
        "R06": 2084,
        "R07": 25,
        "R08": 459,
        "L01": 928,
    }
