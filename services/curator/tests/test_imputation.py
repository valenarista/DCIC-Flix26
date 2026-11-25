import asyncio
import json

import httpx
import pytest
from tests.documents import NOW, oid, review
from tests.fake_llm import FakeLlm

from app.imputation import (
    Example,
    Imputer,
    example_pool,
    pick_few_shot,
    rating_metrics,
)
from app.pipeline import Audit
from dcicflix_shared.contracts.documents import AuditEvent, LlmEvidence
from dcicflix_shared.llm import LlmClient, LlmUnavailableError


def unrated(n: int, comment: str) -> dict:
    return review(oid(1), _id=oid(n), user_id=f"usr_{n:04d}", rating=None, comment=comment)


def impute(reviews, llm, **options):
    audit = Audit("cur-test", NOW)
    progress = []

    async def on_progress(done, total):
        progress.append((done, total))

    imputed, summary = asyncio.run(
        Imputer(llm, concurrency=2, **options).run(reviews, audit, on_progress)
    )
    return imputed, summary, audit, progress


def test_reviews_with_the_same_text_share_one_inference():
    reviews = [
        unrated(10, "Great film."),
        unrated(11, "  great   FILM. "),
        unrated(12, "Dull and long."),
        review(oid(1), _id=oid(13), rating=3, comment="Fine."),
    ]
    llm = FakeLlm({"Great film.": 5, "Dull and long.": 1})

    imputed, summary, audit, progress = impute(reviews, llm)

    assert sorted(call["user"] for call in llm.calls) == [
        'Review: "Dull and long."',
        'Review: "Great film."',
    ]
    assert [(r["rating"], r.get("rating_source")) for r in imputed] == [
        (5, "llm"),
        (5, "llm"),
        (1, "llm"),
        (3, None),
    ]
    events = [AuditEvent.model_validate(event) for event in audit.events]
    assert [(e.entity_id, e.action) for e in events] == [
        (str(oid(10)), "imputed"),
        (str(oid(11)), "imputed"),
        (str(oid(12)), "imputed"),
    ]
    shared = LlmEvidence.model_validate(events[1].evidence)
    assert (shared.group_size, shared.representative) == (2, str(oid(10)))
    assert shared.text_hash == LlmEvidence.model_validate(events[0].evidence).text_hash
    assert events[1].before == {"rating": None, "comment": "  great   FILM. "}
    assert (summary.reviews, summary.texts, summary.imputed, summary.unresolved) == (3, 2, 3, 0)
    assert summary.stars == [1, 0, 0, 0, 2]
    assert progress[0] == (0, 2) and progress[-1] == (2, 2)


def test_invalid_responses_leave_the_review_flagged_without_rating():
    reviews = [unrated(10, "Hmm."), unrated(11, "Hmm.")]

    imputed, summary, audit, _ = impute(reviews, FakeLlm({"Hmm.": None}))

    assert [r["rating"] for r in imputed] == [None, None]
    assert {event["action"] for event in audit.events} == {"flagged"}
    assert audit.events[0]["evidence"]["reason"] == "invalid_response"
    assert (summary.imputed, summary.unresolved) == (0, 2)


def test_text_limit_skips_the_remaining_texts():
    reviews = [unrated(10, "First."), unrated(11, "Second."), unrated(12, "Third.")]
    llm = FakeLlm()

    imputed, summary, audit, progress = impute(reviews, llm, text_limit=1)

    assert [call["user"] for call in llm.calls] == ['Review: "First."']
    assert [r["rating"] for r in imputed] == [4, None, None]
    assert [event["evidence"]["reason"] for event in audit.events] == [None, "skipped", "skipped"]
    assert progress[-1] == (1, 1)


def test_template_agreement_compares_with_the_rating_of_the_same_text():
    reviews = [
        unrated(10, "Loved it."),
        unrated(11, "Never seen before."),
        review(oid(1), _id=oid(20), rating=5, comment="Loved it."),
    ]

    _, summary, _, _ = impute(reviews, FakeLlm({"Loved it.": 4}))

    agreement = summary.template_agreement
    assert (agreement.n, agreement.exact, agreement.within_1) == (1, 0.0, 1.0)
    assert agreement.confusion[4][3] == 1


def test_few_shot_never_shows_a_text_that_has_to_be_imputed():
    reviews = [unrated(10, "Loved it.")]
    for n, (rating, comment) in enumerate(
        [
            (5, "Loved it."),
            (5, "Pure joy."),
            (4, "A solid 4 stars."),
            (4, "Very good."),
            (1, "Awful."),
        ],
        start=20,
    ):
        reviews.append(
            review(oid(1), _id=oid(n), user_id=f"usr_{n:04d}", rating=rating, comment=comment)
        )
    llm = FakeLlm()

    _, summary, _, _ = impute(reviews, llm)

    system = llm.calls[0]["system"]
    assert 'Review: "Loved it."' not in system
    assert "4 stars" not in system
    assert 'Review: "Pure joy."\nRating: 5' in system
    assert summary.few_shot_ids == [str(oid(24)), str(oid(23)), str(oid(21))]
    assert summary.system_prompt == system


def test_texts_with_conflicting_ratings_are_not_examples():
    rated = [
        Example("a", "Okay.", 2),
        Example("b", "okay.", 4),
        Example("c", "Great.", 5),
    ]

    pool = example_pool(rated, excluded=set())

    assert pool == {5: [Example("c", "Great.", 5)]}
    assert pick_few_shot(pool) == [Example("c", "Great.", 5)]


def test_rating_metrics():
    metrics = rating_metrics([(5, 5), (4, 5), (2, 4), (3, None)])

    assert (metrics.n, metrics.unresolved) == (4, 1)
    assert (metrics.exact, metrics.within_1) == (0.25, 0.5)
    assert metrics.mae == 1
    assert metrics.confusion[3][4] == 1 and sum(map(sum, metrics.confusion)) == 3


class FakeCache:
    def __init__(self) -> None:
        self.docs: dict[str, dict] = {}

    async def find_one(self, query):
        return self.docs.get(query["_id"])

    async def replace_one(self, query, document, upsert):
        self.docs[query["_id"]] = document


def ollama(answers: list[int | None], calls: list[str]) -> httpx.MockTransport:
    """Responde en orden; `None` es Ollama caído (503 en todos los reintentos)."""
    pending = iter(answers)

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(json.loads(request.content)["messages"][1]["content"])
        rating = next(pending)
        if rating is None:
            return httpx.Response(503)
        content = json.dumps({"rating": rating, "confidence": 0.8, "rationale": "Tone."})
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    return httpx.MockTransport(handler)


def test_a_restarted_imputation_reuses_the_cached_inferences(monkeypatch):
    async def instant(_delay):
        return None

    monkeypatch.setattr("dcicflix_shared.retry.asyncio.sleep", instant)
    reviews = [unrated(10, "One."), unrated(11, "Two."), unrated(12, "Three.")]
    cache = FakeCache()

    async def run(answers, calls):
        http = httpx.AsyncClient(base_url="http://ollama", transport=ollama(answers, calls))
        llm = LlmClient(http, "llama3.2:3b", cache)

        async def on_progress(done, total):
            return None

        return await Imputer(llm, concurrency=1).run(reviews, Audit("cur-test", NOW), on_progress)

    first_calls: list[str] = []
    with pytest.raises(LlmUnavailableError):
        asyncio.run(run([3, None, None, None], first_calls))

    second_calls: list[str] = []
    imputed, _ = asyncio.run(run([2, 1], second_calls))

    assert first_calls[0] == 'Review: "One."'
    assert second_calls == ['Review: "Two."', 'Review: "Three."']
    assert [r["rating"] for r in imputed] == [3, 2, 1]
