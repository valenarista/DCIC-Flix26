import pytest
from pydantic import ValidationError

from dcicflix_shared.contracts.documents import AuditEvent, AuditRun, Movie, Review

MOVIE_ID = "573a1390f29313caabcd4135"

# Ejemplo de PLAN.md §5.3, tal como lo devuelve Mongo
REVIEW_DOC = {
    "_id": "5a9427648b0beebeb69579e7",
    "user_id": "usr_0042",
    "user_name": "Leo Roberts",
    "movie_id": MOVIE_ID,
    "rating": 4,
    "rating_source": "original",
    "text": "A landmark of early cinema...",
    "date": "2012-03-26T23:20:16Z",
    "source": "seed",
    "interaction_id": None,
}


def test_mongo_id_is_read_as_id():
    review = Review.model_validate(REVIEW_DOC)
    assert review.id == REVIEW_DOC["_id"]
    assert "_id" not in review.model_dump()


def test_junk_comment_keeps_the_vote_without_text():
    assert Review.model_validate({**REVIEW_DOC, "text": None}).rating == 4


def test_unresolved_imputation_has_neither_rating_nor_source():
    review = Review.model_validate({**REVIEW_DOC, "rating": None, "rating_source": None})
    assert review.rating is None


@pytest.mark.parametrize(
    "changes",
    [
        {"rating": None},
        {"rating_source": None},
        {"rating": None, "rating_source": None, "text": None},
        {"rating": 9},
        {"movie_id": "not-an-object-id"},
    ],
)
def test_invalid_review_is_rejected(changes):
    with pytest.raises(ValidationError):
        Review.model_validate({**REVIEW_DOC, **changes})


@pytest.mark.parametrize(
    "changes",
    [
        {"title": ""},
        {"year": 1879},
        {"year": 2027},
        {"runtime": -95},
        {"imdb": {"rating": 78}},
    ],
)
def test_out_of_range_movie_is_rejected(changes):
    with pytest.raises(ValidationError):
        Movie.model_validate({"_id": MOVIE_ID, "title": "Heat", **changes})


@pytest.mark.parametrize(("rule", "valid"), [("M07", True), ("UNCLASSIFIED", True), ("X1", False)])
def test_audit_event_rule_format(rule, valid):
    event = {
        "run_id": "cur-20261120-1800",
        "rule": rule,
        "entity": "movie",
        "entity_id": MOVIE_ID,
        "action": "flagged",
        "before": {},
        "after": {},
        "ts": "2026-11-20T18:07:31Z",
    }
    if valid:
        assert AuditEvent.model_validate(event).rule == rule
    else:
        with pytest.raises(ValidationError):
            AuditEvent.model_validate(event)


def test_audit_run_counts_corrections_by_rule_and_action():
    run = AuditRun.model_validate(
        {
            "run_id": "cur-20261120-180004",
            "rules_version": 1,
            "status": "done",
            "started_at": "2026-11-20T18:00:04Z",
            "diagnosis": {"M07": 701, "UNCLASSIFIED": 0},
            "corrections": {"M07": {"merged": 701}, "R01": {"updated": 840, "flagged": 70}},
        }
    )
    assert run.corrections["R01"]["flagged"] == 70
    with pytest.raises(ValidationError):
        AuditRun.model_validate({**run.model_dump(), "corrections": {"M07": {"fixed": 1}}})
