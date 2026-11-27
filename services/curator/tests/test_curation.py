import asyncio
import json

import pytest
from tests.documents import NOW, movie, oid, review
from tests.fake_llm import FakeLlm

from app import curation
from app.curation import announce, curate
from app.imputation import Imputer
from app.pipeline import RULES_VERSION
from dcicflix_shared.state import STATE_ID


class FakeCursor:
    def __init__(self, documents):
        self._documents = documents

    async def to_list(self):
        return [dict(document) for document in self._documents]


class FakeCollection:
    def __init__(self, db, name):
        self.db, self.name = db, name
        self.documents = []
        self.indexes = []

    def find(self, query=None):
        query = query or {}
        matches = [d for d in self.documents if all(d.get(k) == v for k, v in query.items())]
        return FakeCursor(matches)

    async def drop(self):
        self.db.collections.pop(self.name, None)

    async def insert_many(self, documents, ordered=True):
        self.db.collections[self.name] = self
        self.documents.extend(dict(document) for document in documents)

    async def create_indexes(self, indexes):
        self.db.collections[self.name] = self
        self.indexes.extend(indexes)

    async def rename(self, name, dropTarget=False):
        assert dropTarget
        del self.db.collections[self.name]
        self.name = name
        self.db.collections[name] = self

    async def replace_one(self, query, document, upsert=False):
        self.db.collections[self.name] = self
        self.documents = [d for d in self.documents if d["run_id"] != query["run_id"]]
        self.documents.append(document)

    async def update_one(self, query, update, upsert=False):
        self.db.collections[self.name] = self
        if not self.documents:
            self.documents.append({"_id": query["_id"]})
        for path, value in update["$set"].items():
            section, name = path.split(".")
            self.documents[0].setdefault(section, {})[name] = value


class FakeDatabase:
    def __init__(self, **collections):
        self.collections = {}
        for name, documents in collections.items():
            collection = self.collections[name] = FakeCollection(self, name)
            collection.documents = documents

    def __getitem__(self, name):
        return self.collections.get(name) or FakeCollection(self, name)

    def __getattr__(self, name):
        return self[name]


class FailingDatabase(FakeDatabase):
    def __getitem__(self, name):
        collection = super().__getitem__(name)
        if name.endswith("_staging"):

            async def broken(*args, **kwargs):
                raise RuntimeError("mongo went away")

            collection.insert_many = broken
        return collection


def state(db):
    [document] = db.system_state.documents
    assert document["_id"] == STATE_ID
    return document


def test_curation_publishes_the_clean_catalog():
    db = FakeDatabase()
    raw = FakeDatabase(movies=[movie(1), movie(2, title="Heat ")], reviews=[review(oid(2))])

    run_id, catalog = asyncio.run(curate(db, raw, NOW, Imputer(FakeLlm(), 1)))

    assert run_id == "cur-20261123-000000"
    published = {"system_state", "audit_runs", "movies", "reviews", "audit_events"}
    assert set(db.collections) == published
    assert [m["_id"] for m in db.movies.documents] == [str(oid(1))]
    assert [r["movie_id"] for r in db.reviews.documents] == [str(oid(1))]
    assert {e["rule"] for e in db.audit_events.documents} == {"M01", "M07", "R02"}
    assert state(db)["catalog"] == {"active": "clean", "version": run_id}
    curation_state = state(db)["curation"]
    assert (curation_state["status"], curation_state["rules_version"], curation_state["step"]) == (
        "done",
        RULES_VERSION,
        None,
    )
    [audit_run] = db.audit_runs.documents
    assert audit_run["status"] == "done"
    assert audit_run["diagnosis"]["M07"] == 1
    assert audit_run["corrections"]["M07"] == {"merged": 1}
    assert audit_run["postconditions"]["reviews"] == 1
    assert set(audit_run["durations"]) == {
        "diagnosis",
        "movies",
        "reviews",
        "imputation",
        "validation",
        "publication",
    }
    assert catalog.postconditions.movies == 1


def test_new_curation_keeps_the_user_votes_of_the_previous_catalog():
    vote = {
        "_id": str(oid(900)),
        "user_id": "usr_0002",
        "user_name": "Ana Paz",
        "movie_id": str(oid(1)),
        "rating": 5,
        "rating_source": "user",
        "text": None,
        "date": NOW,
        "source": "user",
        "interaction_id": "int-1",
    }
    seed = {"_id": str(oid(800)), "source": "seed"}
    db = FakeDatabase(reviews=[seed, vote])
    raw = FakeDatabase(movies=[movie(1)], reviews=[review(oid(1))])

    _, catalog = asyncio.run(curate(db, raw, NOW, Imputer(FakeLlm(), 1)))

    assert [r["source"] for r in db.reviews.documents] == ["seed", "user"]
    assert vote in db.reviews.documents
    assert seed not in db.reviews.documents
    [audit_run] = db.audit_runs.documents
    assert audit_run["postconditions"]["reviews"] == catalog.postconditions.reviews == 2


def test_failed_curation_keeps_the_previous_catalog():
    previous = [{"_id": "old"}]
    db = FailingDatabase(movies=previous)
    raw = FakeDatabase(movies=[movie(1)], reviews=[review(oid(1))])

    with pytest.raises(RuntimeError):
        asyncio.run(curate(db, raw, NOW, Imputer(FakeLlm(), 1)))

    assert db.movies.documents == previous
    assert state(db)["curation"]["status"] == "failed"
    assert "catalog" not in state(db)
    [audit_run] = db.audit_runs.documents
    assert audit_run["status"] == "failed"
    assert "mongo went away" in audit_run["error"]


def test_announce_publishes_catalog_cleaned(monkeypatch):
    sent = []

    async def fake_publish(channel, exchange, routing_key, body, *, correlation_id=None):
        sent.append((exchange, routing_key, json.loads(body), correlation_id))

    monkeypatch.setattr(curation, "publish", fake_publish)
    db = FakeDatabase()
    raw = FakeDatabase(movies=[movie(1)], reviews=[review(oid(1))])
    run_id, catalog = asyncio.run(curate(db, raw, NOW, Imputer(FakeLlm(), 1)))

    asyncio.run(announce(None, "curator", run_id, catalog))

    [(exchange, routing_key, body, correlation_id)] = sent
    assert (exchange, routing_key, correlation_id) == ("dcicflix.events", "catalog.cleaned", run_id)
    assert body["payload"] == {
        "run_id": run_id,
        "catalog_version": run_id,
        "counts": {"movies": 1, "reviews": 1},
    }


def test_curation_imputes_missing_ratings_before_publishing():
    unrated = review(oid(1), user_id="usr_0002", rating=None, comment="Loved every minute.")
    db = FakeDatabase()
    raw = FakeDatabase(movies=[movie(1)], reviews=[review(oid(1)), unrated])
    llm = FakeLlm(default=5)

    asyncio.run(curate(db, raw, NOW, Imputer(llm, 1)))

    published = {r["_id"]: r for r in db.reviews.documents}[str(unrated["_id"])]
    assert (published["rating"], published["rating_source"]) == (5, "llm")
    assert [call["user"] for call in llm.calls] == ['Review: "Loved every minute."']
    [audit_run] = db.audit_runs.documents
    assert audit_run["corrections"]["L01"] == {"imputed": 1}
    assert audit_run["imputation"]["stars"] == [0, 0, 0, 0, 1]
    assert audit_run["postconditions"]["detectors"]["L01"] == 0
    assert state(db)["curation"]["progress"] is None


def test_curation_logs_the_imputation_progress(caplog):
    unrated = review(oid(1), user_id="usr_0002", rating=None, comment="Loved every minute.")
    db = FakeDatabase()
    raw = FakeDatabase(movies=[movie(1)], reviews=[unrated])

    with caplog.at_level("INFO", logger="app.curation"):
        asyncio.run(curate(db, raw, NOW, Imputer(FakeLlm(default=5), 1)))

    progress = [r.getMessage() for r in caplog.records if "imputation progress" in r.getMessage()]
    assert progress == ["imputation progress: 0/1 texts", "imputation progress: 1/1 texts"]
