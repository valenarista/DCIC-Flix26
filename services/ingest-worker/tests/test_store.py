"""Contra un Mongo real: los mocks no reproducen el índice único ni los updates atómicos.
Se saltan solos si no hay MONGO_TEST_URI (el CI levanta un Mongo y la define)."""

import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from pymongo import AsyncMongoClient

from app.store import UpsertOutcome, find_user_name, movie_exists, record_result, upsert_review
from dcicflix_shared.contracts.documents import Review
from dcicflix_shared.contracts.messages import InteractionSubmit

MONGO_TEST_URI = os.environ.get("MONGO_TEST_URI")

pytestmark = [
    pytest.mark.anyio,
    pytest.mark.skipif(not MONGO_TEST_URI, reason="MONGO_TEST_URI no definida"),
]

MOVIE_ID = "573a1390f29313caabcd4135"
OTHER_MOVIE_ID = "573a1390f29313caabcd4136"
T0 = datetime(2026, 11, 24, 18, 0, 0, tzinfo=UTC)


@pytest.fixture
async def db():
    client = AsyncMongoClient(MONGO_TEST_URI, tz_aware=True)
    database = client[f"test_{uuid4().hex}"]
    await database.reviews.create_index([("user_id", 1), ("movie_id", 1)], unique=True)
    await database.movies.insert_one({"_id": MOVIE_ID, "title": "Heat"})
    await database.reviews.insert_one(
        {
            "_id": "5a9427648b0beebeb69579e7",
            "user_id": "usr_0042",
            "user_name": "Ana",
            "movie_id": OTHER_MOVIE_ID,
            "rating": 3,
            "rating_source": "original",
            "text": "Correcta.",
            "date": T0 - timedelta(days=30),
            "source": "seed",
            "interaction_id": None,
        }
    )
    yield database
    await client.drop_database(database.name)
    await client.close()


def make_submit(rating: int = 4, text: str = "Gran película, el final me sorprendió."):
    return InteractionSubmit(
        interaction_id=uuid4(), user_id="usr_0042", movie_id=MOVIE_ID, rating=rating, text=text
    )


async def test_lookups(db):
    assert await movie_exists(db, MOVIE_ID)
    assert not await movie_exists(db, "ffffffffffffffffffffffff")
    assert await find_user_name(db, "usr_0042") == "Ana"
    assert await find_user_name(db, "usr_9999") is None


async def test_first_vote_creates_a_valid_review(db):
    submit = make_submit()

    outcome = await upsert_review(db, submit, T0, "Ana")

    assert outcome is UpsertOutcome.CREATED
    stored = await db.reviews.find_one({"user_id": "usr_0042", "movie_id": MOVIE_ID})
    review = Review.model_validate(stored)
    assert review.source == "user"
    assert review.rating_source == "user"
    assert review.interaction_id == str(submit.interaction_id)


async def test_newer_vote_replaces_the_previous_one(db):
    await upsert_review(db, make_submit(rating=2), T0, "Ana")
    newer = make_submit(rating=5)

    outcome = await upsert_review(db, newer, T0 + timedelta(minutes=1), "Ana")

    assert outcome is UpsertOutcome.UPDATED
    assert await db.reviews.count_documents({"user_id": "usr_0042", "movie_id": MOVIE_ID}) == 1
    stored = await db.reviews.find_one({"user_id": "usr_0042", "movie_id": MOVIE_ID})
    assert stored["rating"] == 5
    assert stored["interaction_id"] == str(newer.interaction_id)


async def test_older_vote_does_not_revert_a_newer_one(db):
    await upsert_review(db, make_submit(rating=5), T0 + timedelta(minutes=1), "Ana")

    outcome = await upsert_review(db, make_submit(rating=1), T0, "Ana")

    assert outcome is UpsertOutcome.SUPERSEDED
    stored = await db.reviews.find_one({"user_id": "usr_0042", "movie_id": MOVIE_ID})
    assert stored["rating"] == 5


async def test_redelivery_is_idempotent(db):
    submit = make_submit()
    await upsert_review(db, submit, T0, "Ana")

    outcome = await upsert_review(db, submit, T0, "Ana")

    assert outcome is UpsertOutcome.REDELIVERED
    assert await db.reviews.count_documents({"user_id": "usr_0042", "movie_id": MOVIE_ID}) == 1


async def test_vote_over_a_seed_review_replaces_it(db):
    submit = InteractionSubmit(
        interaction_id=uuid4(),
        user_id="usr_0042",
        movie_id=OTHER_MOVIE_ID,
        rating=5,
        text="La volví a ver y mejora.",
    )

    outcome = await upsert_review(db, submit, T0, "Ana")

    assert outcome is UpsertOutcome.UPDATED
    stored = await db.reviews.find_one({"user_id": "usr_0042", "movie_id": OTHER_MOVIE_ID})
    assert stored["source"] == "user"
    assert stored["_id"] == "5a9427648b0beebeb69579e7"


async def test_vote_replaces_a_seed_review_even_with_a_future_date(db):
    await db.reviews.update_one(
        {"_id": "5a9427648b0beebeb69579e7"}, {"$set": {"date": T0 + timedelta(days=365)}}
    )
    submit = InteractionSubmit(
        interaction_id=uuid4(),
        user_id="usr_0042",
        movie_id=OTHER_MOVIE_ID,
        rating=5,
        text="Actualizo la reseña semilla con fecha futura.",
    )

    outcome = await upsert_review(db, submit, T0, "Ana")

    assert outcome is UpsertOutcome.UPDATED
    stored = await db.reviews.find_one({"user_id": "usr_0042", "movie_id": OTHER_MOVIE_ID})
    assert stored["source"] == "user"
    assert stored["rating"] == 5
    assert stored["date"] == T0


async def test_concurrent_duplicate_key_still_lets_newer_vote_win(db):
    older = make_submit(rating=2, text="Voto anterior en carrera concurrente.")
    newer = make_submit(rating=5, text="Voto más nuevo que llega casi a la vez.")
    real_reviews = db.reviews

    class RacingReviews:
        def __init__(self) -> None:
            self.calls = 0

        async def update_one(self, query, update):
            self.calls += 1
            if self.calls == 1:
                # Simula que el voto viejo se insertó justo después del primer update_one.
                await upsert_review(db, older, T0, "Ana")
                return await real_reviews.update_one({"_id": "__never__"}, update)
            return await real_reviews.update_one(query, update)

        def __getattr__(self, name: str):
            return getattr(real_reviews, name)

    class RacingDb:
        reviews = RacingReviews()

    outcome = await upsert_review(RacingDb(), newer, T0 + timedelta(seconds=1), "Ana")

    assert outcome is UpsertOutcome.UPDATED
    stored = await db.reviews.find_one({"user_id": "usr_0042", "movie_id": MOVIE_ID})
    assert stored["rating"] == 5
    assert stored["interaction_id"] == str(newer.interaction_id)


async def test_record_result_is_idempotent(db):
    submit = make_submit()

    await record_result(db, submit, "persisted")
    await record_result(db, submit, "rejected", reason="UNKNOWN_MOVIE")

    entries = await db.interaction_log.find({"_id": str(submit.interaction_id)}).to_list()
    assert len(entries) == 1
    assert entries[0]["status"] == "rejected"
    assert entries[0]["reason"] == "UNKNOWN_MOVIE"
