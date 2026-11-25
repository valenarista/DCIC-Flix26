"""Contra un Mongo real, como test_catalog: se saltan solos sin MONGO_TEST_URI."""

import os
from datetime import UTC, datetime
from uuid import uuid4

import httpx
import pytest
from pymongo import AsyncMongoClient

from app.main import app

MONGO_TEST_URI = os.environ.get("MONGO_TEST_URI")

pytestmark = [
    pytest.mark.anyio,
    pytest.mark.skipif(not MONGO_TEST_URI, reason="MONGO_TEST_URI no definida"),
]

PUBLISHED = "cur-20261120-180000"
RUNNING = "cur-20261121-090000"
TS = datetime(2026, 11, 20, 18, 7, 31, tzinfo=UTC)


def audit_run(run_id: str, status: str) -> dict:
    return {
        "run_id": run_id,
        "rules_version": 2,
        "status": status,
        "started_at": TS,
        "durations": {"diagnosis": 1.5},
        "diagnosis": {"M01": 2, "L01": 1},
        "corrections": {"M01": {"updated": 2}, "L01": {"imputed": 1}},
    }


def event(rule: str, entity: str, entity_id: str, action: str) -> dict:
    return {
        "run_id": PUBLISHED,
        "rule": rule,
        "entity": entity,
        "entity_id": entity_id,
        "action": action,
        "before": {},
        "after": {},
        "evidence": None,
        "ts": TS,
    }


EVENTS = [
    event("M01", "movie", "573a1390f29313caabcd0001", "updated"),
    event("M01", "movie", "573a1390f29313caabcd0002", "updated"),
    event("L01", "review", "5a9427648b0beebeb69579e1", "imputed"),
    event("L01", "review", "5a9427648b0beebeb69579e2", "flagged"),
]


@pytest.fixture
async def mongo():
    client = AsyncMongoClient(MONGO_TEST_URI, tz_aware=True)
    db = client[f"clean_{uuid4().hex}"]
    await db.audit_runs.insert_many([audit_run(PUBLISHED, "done"), audit_run(RUNNING, "running")])
    await db.audit_events.insert_many([dict(item) for item in EVENTS])
    app.state.db = db
    yield db
    await client.drop_database(db.name)
    await client.close()


@pytest.fixture
async def api(mongo):
    await mongo.system_state.insert_one(
        {"_id": "pipeline", "catalog": {"active": "clean", "version": PUBLISHED}}
    )
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


async def test_summary_is_the_published_run_even_while_another_one_runs(api):
    summary = (await api.get("/api/audit/summary")).json()

    assert summary["run_id"] == PUBLISHED
    assert summary["status"] == "done"
    assert summary["corrections"]["L01"] == {"imputed": 1}


async def test_without_a_published_catalog_the_audit_is_not_ready(api, mongo):
    await mongo.system_state.update_one(
        {"_id": "pipeline"}, {"$set": {"catalog": {"active": "raw", "version": None}}}
    )

    for path in ("/api/audit/summary", "/api/audit/events"):
        response = await api.get(path)
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "AUDIT_NOT_READY"


async def test_events_filter_by_rule_entity_action_and_id_prefix(api):
    async def ids(query: str) -> list[str]:
        page = (await api.get(f"/api/audit/events?{query}")).json()
        return [item["entity_id"] for item in page["items"]]

    assert len(await ids("")) == 4
    assert await ids("rule=M01") == [EVENTS[0]["entity_id"], EVENTS[1]["entity_id"]]
    assert await ids("entity=review&action=flagged") == [EVENTS[3]["entity_id"]]
    assert await ids("q=5a9427648b") == [EVENTS[2]["entity_id"], EVENTS[3]["entity_id"]]
    assert await ids("q=573a1390f29313caabcd0002") == [EVENTS[1]["entity_id"]]


async def test_events_are_paginated_in_insertion_order(api):
    second = (await api.get("/api/audit/events?page=2&size=3")).json()

    assert (second["total"], second["page"], second["size"]) == (4, 2, 3)
    assert [item["entity_id"] for item in second["items"]] == [EVENTS[3]["entity_id"]]


async def test_events_reject_ids_that_are_not_hex(api):
    response = await api.get("/api/audit/events?q=.*")

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
