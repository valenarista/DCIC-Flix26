import asyncio

from tests.documents import NOW, oid
from tests.fake_llm import FakeLlm

from app.calibration import calibrate, calibrate_run
from app.imputation import PROMPT_VERSION
from dcicflix_shared.contracts.documents import AuditRun, Imputation


def clean_review(n: int, text: str | None, rating: int | None, source: str | None) -> dict:
    return {
        "_id": str(oid(n)),
        "text": text,
        "rating": rating,
        "rating_source": source,
        "source": "user" if source == "user" else "seed",
    }


def imputation(few_shot_ids: list[str]) -> Imputation:
    return Imputation(
        model="fake-llm",
        prompt_version=PROMPT_VERSION,
        system_prompt="rubric and examples",
        few_shot_ids=few_shot_ids,
        reviews=1,
        texts=1,
        imputed=1,
        unresolved=0,
        stars=[0, 0, 0, 1, 0],
    )


class Cursor:
    def __init__(self, documents):
        self.documents = documents

    async def to_list(self):
        return list(self.documents)


class Reviews:
    def __init__(self, documents):
        self.documents = documents

    def find(self, query):
        return Cursor(d for d in self.documents if d["source"] == query["source"])


class AuditRuns:
    def __init__(self, documents):
        self.documents = documents

    async def find_one(self, query):
        return next((d for d in self.documents if d["run_id"] == query["run_id"]), None)

    async def update_one(self, query, update):
        document = await self.find_one(query)
        document.update(update["$set"])


class Db:
    def __init__(self, reviews, runs=()):
        self.reviews = Reviews(reviews)
        self.audit_runs = AuditRuns(list(runs))


REVIEWS = [
    clean_review(1, "Loved it.", 5, "original"),
    clean_review(2, "Boring mess.", 1, "original"),
    clean_review(3, "Pretty good.", 4, "original"),
    clean_review(4, "Pretty good.", 4, "llm"),
    clean_review(5, "Example text.", 2, "original"),
    clean_review(6, "My own vote.", 3, "user"),
    clean_review(7, None, 3, "original"),
    clean_review(8, "Update: Changed my mind after rewatching. Awful.", 5, "original"),
]


def test_calibration_hides_known_ratings_and_skips_texts_the_model_saw():
    llm = FakeLlm({"Loved it.": 5, "Boring mess.": 2})

    result = asyncio.run(
        calibrate(Db(REVIEWS), llm, imputation([str(oid(5))]), per_star=10, concurrency=2)
    )

    assert sorted(call["user"] for call in llm.calls) == [
        'Review: "Boring mess."',
        'Review: "Loved it."',
    ]
    assert {call["system"] for call in llm.calls} == {"rubric and examples"}
    assert (result.metrics.n, result.metrics.exact, result.metrics.within_1) == (2, 0.5, 1.0)
    assert result.metrics.confusion[0][1] == 1


def run_document(**fields) -> dict:
    run = AuditRun(run_id="cur-1", rules_version=2, status="done", started_at=NOW, **fields)
    return run.model_dump()


def test_calibration_is_stored_once_per_run():
    db = Db(REVIEWS, [run_document(imputation=imputation([]))])
    llm = FakeLlm()

    asyncio.run(calibrate_run(db, llm, "cur-1", per_star=10, concurrency=1))
    calls = len(llm.calls)
    asyncio.run(calibrate_run(db, llm, "cur-1", per_star=10, concurrency=1))

    [document] = db.audit_runs.documents
    assert AuditRun.model_validate(document).calibration.metrics.n == calls == 3
    assert len(llm.calls) == calls


def test_calibration_can_be_disabled():
    db = Db(REVIEWS, [run_document(imputation=imputation([]))])
    llm = FakeLlm()

    asyncio.run(calibrate_run(db, llm, "cur-1", per_star=0, concurrency=1))

    assert llm.calls == []
    assert db.audit_runs.documents[0]["calibration"] is None
