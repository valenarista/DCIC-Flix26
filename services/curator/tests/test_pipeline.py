from datetime import UTC, datetime

import pytest
from tests.documents import NOW, load_raw, movie, oid, review

from app.pipeline import (
    Audit,
    CurationError,
    clean_movies,
    clean_reviews,
    diagnose,
    keep_user_reviews,
    validate,
)


def run(movies, reviews):
    audit = Audit("cur-test", NOW)
    kept_movies = clean_movies(movies, audit)
    kept_reviews = clean_reviews(reviews, kept_movies, audit)
    return validate(kept_movies, kept_reviews, audit, NOW), audit


def events(audit, rule):
    return [event for event in audit.events if event["rule"] == rule]


def test_clean_documents_follow_the_contract():
    catalog, audit = run([movie(1)], [review(oid(1))])

    assert audit.events == []
    assert catalog.movies[0]["_id"] == str(oid(1))
    assert catalog.reviews[0] | {"date": None} == {
        "_id": catalog.reviews[0]["_id"],
        "user_id": "usr_0001",
        "user_name": "Leo Roberts",
        "movie_id": str(oid(1)),
        "rating": 4,
        "rating_source": "original",
        "text": "Tense and beautifully shot.",
        "date": None,
        "source": "seed",
        "interaction_id": None,
    }
    assert "user_email" not in catalog.reviews[0]


def test_duplicates_are_merged_after_normalizing_titles():
    # La canónica es la más completa aunque le falte `rated`, que se completa con la copia.
    canonical = movie(1, rated=None, plot="A heist.", poster="heat.jpg")
    copy = movie(2, title="  Heat ")
    catalog, audit = run([canonical, copy], [])

    assert [m["_id"] for m in catalog.movies] == [str(oid(1))]
    assert catalog.movies[0]["rated"] == "R"
    assert catalog.movies[0]["merged_from"] == [str(oid(2))]
    [merged] = events(audit, "M07")
    assert (merged["entity_id"], merged["action"]) == (str(oid(2)), "merged")
    assert merged["after"] == {"merged_into": str(oid(1))}


def test_review_of_a_copy_is_remapped_instead_of_deleted_as_orphan():
    old = review(oid(2), user_id="usr_0001", date=datetime(2020, 1, 1, tzinfo=UTC))
    new = review(oid(1), user_id="usr_0001")
    other = review(oid(2), user_id="usr_0002")
    catalog, audit = run([movie(1), movie(2, title="Heat ")], [old, new, other])

    assert {r["user_id"]: r["movie_id"] for r in catalog.reviews} == {
        "usr_0001": str(oid(1)),
        "usr_0002": str(oid(1)),
    }
    assert events(audit, "R03") == []
    [duplicate] = events(audit, "R05")
    assert duplicate["entity_id"] == str(old["_id"])
    assert duplicate["evidence"] == {"kept": str(new["_id"])}


def test_deleted_reviews_get_no_other_corrections():
    anonymous = review(oid(1), user_id="", date="yesterday", rating="4")
    orphan = review(oid(9), date="yesterday")
    catalog, audit = run([movie(1)], [anonymous, orphan])

    assert catalog.reviews == []
    assert [(e["rule"], e["action"]) for e in audit.events] == [
        ("R08", "deleted"),
        ("R03", "deleted"),
    ]


def test_junk_comment_keeps_a_valid_vote_and_deletes_one_without_rating():
    keeps = review(oid(1), user_id="usr_0001", comment="...")
    deleted = review(oid(1), user_id="usr_0002", comment="asdf", rating=999)
    catalog, audit = run([movie(1)], [keeps, deleted])

    [kept] = catalog.reviews
    assert (kept["user_id"], kept["text"], kept["rating"]) == ("usr_0001", None, 4)
    assert [e["action"] for e in events(audit, "R04")] == ["updated", "deleted"]


def test_flagged_rules_survive_validation():
    future = review(oid(1), date=datetime(2027, 1, 8, tzinfo=UTC))
    unrated = review(oid(1), user_id="usr_0002", rating=None)
    catalog, audit = run([movie(1, year=None, released=None)], [future, unrated])

    detectors = catalog.postconditions.detectors
    assert (detectors["M02"], detectors["R07"], detectors["L01"]) == (1, 1, 1)
    assert sorted(e["rule"] for e in audit.events if e["action"] == "flagged") == ["M02", "R07"]
    assert {r["user_id"]: r["rating_source"] for r in catalog.reviews} == {
        "usr_0001": "original",
        "usr_0002": None,
    }


def test_document_outside_the_contract_is_unclassified():
    nameless = review(oid(1), user_name=None)
    catalog, audit = run([movie(1)], [nameless])

    assert catalog.reviews == []
    [event] = events(audit, "UNCLASSIFIED")
    assert (event["entity_id"], event["action"]) == (str(nameless["_id"]), "deleted")
    assert catalog.postconditions.unclassified == 1


def test_reviews_of_an_unclassified_movie_stop_the_publication():
    with pytest.raises(CurationError):
        run([movie(1, cast=[1])], [review(oid(1))])


def user_review(movie_id, **fields):
    """Un voto como lo deja el ingest-worker en `reviews`: ya en forma limpia."""
    return {
        "_id": str(oid(900)),
        "user_id": "usr_0001",
        "user_name": "Leo Roberts",
        "movie_id": str(movie_id),
        "rating": 2,
        "rating_source": "user",
        "text": "Changed my mind.",
        "date": datetime(2026, 11, 20, tzinfo=UTC),
        "source": "user",
        "interaction_id": "int-1",
    } | fields


def test_user_reviews_survive_a_new_curation():
    catalog, audit = run([movie(1), movie(2, title="Ronin")], [review(oid(1))])

    kept = keep_user_reviews(catalog, [user_review(oid(2))], audit)

    assert [(r["movie_id"], r["source"]) for r in kept.reviews] == [
        (str(oid(1)), "seed"),
        (str(oid(2)), "user"),
    ]
    assert kept.postconditions.reviews == 2
    assert audit.events == []


def test_user_vote_replaces_the_seed_review_of_the_same_movie():
    catalog, audit = run([movie(1)], [review(oid(1))])

    kept = keep_user_reviews(catalog, [user_review(oid(1))], audit)

    [only] = kept.reviews
    assert (only["source"], only["rating"], only["interaction_id"]) == ("user", 2, "int-1")
    assert kept.postconditions.reviews == 1


def test_user_vote_on_a_merged_copy_is_remapped():
    catalog, audit = run([movie(1), movie(2, title="Heat ")], [])

    kept = keep_user_reviews(catalog, [user_review(oid(2))], audit)

    assert [r["movie_id"] for r in kept.reviews] == [str(oid(1))]
    [event] = events(audit, "R02")
    assert (event["action"], event["after"]) == ("remapped", {"movie_id": str(oid(1))})


def test_user_vote_on_a_missing_movie_is_audited_as_orphan():
    catalog, audit = run([movie(1)], [])

    kept = keep_user_reviews(catalog, [user_review(oid(7))], audit)

    assert kept.reviews == []
    [event] = events(audit, "R03")
    assert (event["action"], event["before"]) == ("deleted", {"movie_id": str(oid(7))})


def test_curation_of_the_course_dataset():
    """PLAN.md §6.1, paso 9: después del pipeline, cada detector da 0 salvo las reglas que
    solo marcan. L01 suma las reseñas sin rating y las que R06 dejó en null."""
    movies, reviews = load_raw("movies.json.gz"), load_raw("reviews.json.gz")
    diagnosis = diagnose(movies, reviews, NOW)
    catalog, audit = run(movies, reviews)

    post = catalog.postconditions
    flagged = {"M02": 3, "R07": 24, "L01": 2130}
    assert post.detectors == {rule: flagged.get(rule, 0) for rule in diagnosis}
    assert (post.movies, post.reviews, post.unclassified) == (19141, 60206, 0)
    assert sum(audit.corrections["M07"].values()) == diagnosis["M07"]
    assert sum(audit.corrections["R03"].values()) == diagnosis["R03"]
