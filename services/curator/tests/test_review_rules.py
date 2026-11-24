from datetime import UTC, datetime, timedelta

import pytest
from bson import ObjectId
from tests.documents import NOW, load_raw, oid, review

from app.diagnosis import review_anomalies
from app.rules.base import Fix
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

# oid(2) es una copia de oid(1); oid(9) no existe.
CANONICAL = {oid(1): oid(1), oid(2): oid(1), oid(3): oid(3)}


@pytest.mark.parametrize(
    ("date", "expected", "evidence"),
    [
        ("2024-09-16", datetime(2024, 9, 16, tzinfo=UTC), {"format": "iso"}),
        ("16/08/2026", datetime(2026, 8, 16, tzinfo=UTC), {"format": "dd/mm/yyyy"}),
        ("05/05/2024", datetime(2024, 5, 5, tzinfo=UTC), {"format": "dd/mm/yyyy"}),
        (1707057516000, datetime(2024, 2, 4, 14, 38, 36, tzinfo=UTC), {"format": "epoch_ms"}),
        (
            "circa 2023",
            datetime(2023, 7, 1, tzinfo=UTC),
            {"format": "circa", "precision": "year"},
        ),
    ],
)
def test_r01_parses_date(date, expected, evidence):
    assert r01_date.fix(review(oid(1), date=date)) == Fix("updated", {"date": expected}, evidence)


def test_r01_yesterday_is_relative_to_the_document_creation():
    created = datetime(2026, 11, 10, 15, 0, tzinfo=UTC)
    raw = review(oid(1), _id=ObjectId.from_datetime(created), date="yesterday")
    assert r01_date.fix(raw).changes == {"date": created - timedelta(days=1)}


def test_r01_flags_ambiguous_day_month_but_reads_it_as_day_first():
    assert r01_date.fix(review(oid(1), date="06/04/2024")) == Fix(
        "flagged",
        {"date": datetime(2024, 4, 6, tzinfo=UTC)},
        {"reason": "ambiguous", "format": "dd/mm/yyyy"},
    )


@pytest.mark.parametrize("date", ["31/02/2024", "someday", "2024-13-01"])
def test_r01_flags_unparseable_date(date):
    assert r01_date.fix(review(oid(1), date=date)) == Fix(
        "flagged", evidence={"reason": "unparseable"}
    )


@pytest.mark.parametrize("movie_id", [oid(2), str(oid(1)), f" {oid(2)} "])
def test_r02_remaps_to_the_canonical_object_id(movie_id):
    raw = review(movie_id)
    assert r02_movie_id.detect(raw, CANONICAL)
    assert r02_movie_id.fix(raw, CANONICAL) == Fix("remapped", {"movie_id": oid(1)})


def test_r02_leaves_canonical_ids_alone():
    assert not r02_movie_id.detect(review(oid(1)), CANONICAL)


@pytest.mark.parametrize("movie_id", [oid(9), "not-an-id", None])
def test_r03_detects_orphans(movie_id):
    raw = review(movie_id)
    assert r03_orphan.detect(raw, CANONICAL)
    assert not r02_movie_id.detect(raw, CANONICAL)
    assert r03_orphan.fix(raw) == Fix("deleted")


@pytest.mark.parametrize("text", ["ok", "good", "Meh, too long.", "10/10", None])
def test_r04_short_opinions_and_missing_text_are_not_junk(text):
    assert not r04_junk_comment.is_junk_comment(text)


@pytest.mark.parametrize("text", ["", "aaaa", "!!!", "asdfghjkl", "No Comment", 42])
def test_r04_junk_comments(text):
    assert r04_junk_comment.is_junk_comment(text)


def test_r04_keeps_the_vote_without_text():
    assert r04_junk_comment.fix(review(oid(1), comment="...")) == Fix("updated", {"comment": None})


@pytest.mark.parametrize("rating", [None, 999])
def test_r04_deletes_junk_without_a_valid_rating(rating):
    raw = review(oid(1), comment="...", rating=rating)
    assert r04_junk_comment.fix(raw) == Fix("deleted", evidence={"reason": "no_rating"})


def test_r05_vote_key_uses_the_canonical_movie():
    keys = {r05_duplicate_vote.vote_key(review(m), CANONICAL) for m in (oid(1), oid(2))}
    assert keys == {("usr_0001", oid(1))}


def test_r05_prefers_valid_text_then_recency_then_length():
    old, new = datetime(2024, 1, 1, tzinfo=UTC), datetime(2025, 1, 1, tzinfo=UTC)
    with_text = review(oid(1), comment="Great.", date=old)
    without_text = review(oid(1), comment=None, date=new)
    recent = review(oid(1), comment="Fine.", date=new)
    longer = review(oid(1), comment="Fine, but slow.", date=new)

    assert r05_duplicate_vote.pick_kept([without_text, with_text]) is with_text
    assert r05_duplicate_vote.pick_kept([with_text, recent]) is recent
    assert r05_duplicate_vote.pick_kept([recent, longer]) is longer


def test_r05_choice_does_not_depend_on_the_order():
    first, second = review(oid(1)), review(oid(1))
    assert r05_duplicate_vote.pick_kept([first, second]) is r05_duplicate_vote.pick_kept(
        [second, first]
    )


def test_r05_deletes_the_discarded_vote():
    kept, discarded = review(oid(1)), review(oid(1))
    assert r05_duplicate_vote.fix(discarded, kept) == Fix("deleted", evidence={"kept": kept["_id"]})


@pytest.mark.parametrize(
    ("rating", "expected"),
    [("4", 4), (" 5 ", 5), (0, None), (6, None), (10, None), (999, None), (-1, None), ("x", None)],
)
def test_r06_parses_rating(rating, expected):
    assert r06_rating.fix(review(oid(1), rating=rating)) == Fix("updated", {"rating": expected})


def test_r06_bool_is_not_a_rating():
    assert r06_rating.detect(review(oid(1), rating=True))


def test_r07_flags_future_date_without_changing_it():
    raw = review(oid(1), date=NOW + timedelta(days=1))
    assert r07_future_date.detect(raw, NOW)
    assert not r07_future_date.detect(review(oid(1), date=NOW), NOW)
    assert r07_future_date.fix(raw) == Fix("flagged", evidence={"reason": "future_date"})


@pytest.mark.parametrize("user_id", ["usr_0001", "usr_2000"])
def test_r08_accepts_users_of_the_statement(user_id):
    assert not r08_user.detect(review(oid(1), user_id=user_id))


@pytest.mark.parametrize("user_id", ["", "usr_0000", "usr_2001", "Anonymous", None])
def test_r08_deletes_users_outside_the_statement(user_id):
    raw = review(oid(1), user_id=user_id)
    assert r08_user.detect(raw)
    assert r08_user.fix(raw) == Fix("deleted")


def test_review_treatments_clear_the_detectors_on_the_course_dataset():
    """R06 antes que R04, como en el pipeline. Después de los tratamientos solo quedan las
    fechas futuras (R07 solo marca) y los ratings nulos que van a L01."""
    leftovers = []
    for raw in load_raw("reviews.json.gz"):
        if r08_user.detect(raw):
            continue
        fixed = dict(raw)
        for rule in (r01_date, r06_rating):
            if rule.detect(fixed):
                fixed |= rule.fix(fixed).changes
        if r04_junk_comment.detect(fixed):
            fix = r04_junk_comment.fix(fixed)
            if fix.action == "deleted":
                continue
            fixed |= fix.changes
        leftovers.extend(review_anomalies(fixed, NOW))

    assert set(leftovers) <= {"R07", "L01"}
