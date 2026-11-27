import asyncio
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from aio_pika.exceptions import DeliveryError
from fastapi.testclient import TestClient

from app import lifecycle
from app.catalog import load_clean_catalog
from app.lifecycle import LifecycleCoordinator
from app.main import app
from app.model import RecommenderModel
from dcicflix_shared.contracts.messages import (
    CatalogCleaned,
    Envelope,
    InteractionPersisted,
    RecommenderReady,
)
from dcicflix_shared.messaging import (
    EVENTS_EXCHANGE,
    RECOMMENDER_CATALOG_QUEUE,
    RECOMMENDER_INTERACTIONS_QUEUE,
)

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture(autouse=True)
def _reset_app_state():
    app.state.model = None
    app.state.db = None
    app.state.broker = None
    yield
    app.state.model = None
    app.state.db = None
    app.state.broker = None


CLEAN_MOVIES = [
    {
        "_id": "573a1390f29313caabcd0001",
        "title": "Heat",
        "year": 1995,
        "runtime": 170,
        "genres": ["Action", "Crime", "Drama"],
        "directors": ["Michael Mann"],
        "cast": ["Al Pacino", "Robert De Niro"],
        "plot": "A group of high-end professional thieves start to feel the heat from police.",
        "fullplot": "Detailed plot.",
        "poster": None,
        "imdb": {"rating": 8.3, "votes": 1500, "id": 113277},
    },
    {
        "_id": "573a1390f29313caabcd0002",
        "title": "Collateral",
        "year": 2004,
        "runtime": 120,
        "genres": ["Action", "Crime", "Thriller"],
        "directors": ["Michael Mann"],
        "cast": ["Tom Cruise", "Jamie Foxx"],
        "plot": "A cab driver finds himself the hostage of an engaging contract killer.",
        "fullplot": "Detailed plot.",
        "poster": None,
        "imdb": {"rating": 7.5, "votes": 1200, "id": 369339},
    },
]

CLEAN_REVIEWS = [
    {
        "_id": "5a9427648b0beebeb6950001",
        "user_id": "usr_0042",
        "user_name": "Leo Roberts",
        "movie_id": "573a1390f29313caabcd0001",
        "rating": 5,
        "rating_source": "original",
        "text": "Un clásico de suspenso policial.",
        "date": datetime(2024, 3, 26, 20, 0, tzinfo=UTC),
        "source": "seed",
        "interaction_id": None,
    }
]


class FakeCollection:
    def __init__(self, docs: list[dict]) -> None:
        self._docs = docs

    async def find_one(self, query: dict) -> dict | None:
        doc_id = query.get("_id")
        for doc in self._docs:
            if doc.get("_id") == doc_id:
                return dict(doc)
        return None

    async def update_one(self, query: dict, update: dict, upsert: bool = False) -> None:
        doc_id = query.get("_id")
        target = None
        for doc in self._docs:
            if doc.get("_id") == doc_id:
                target = doc
                break
        if target is None:
            if not upsert:
                return
            target = {"_id": doc_id}
            self._docs.append(target)

        for dotted_key, value in update.get("$set", {}).items():
            cursor = target
            parts = dotted_key.split(".")
            for part in parts[:-1]:
                cursor = cursor.setdefault(part, {})
            cursor[parts[-1]] = value

    def find(self, query: dict):
        async def _iter():
            for doc in self._docs:
                if all(doc.get(key) == value for key, value in query.items()):
                    yield dict(doc)

        return _iter()


class FakeDatabase:
    def __init__(self, state_doc: dict) -> None:
        self.system_state = FakeCollection([state_doc])
        self.movies = FakeCollection(list(CLEAN_MOVIES))
        self.reviews = FakeCollection(list(CLEAN_REVIEWS))
        self.recorded_states: list[str] = []

    async def command(self, _cmd: str) -> dict[str, int]:
        return {"ok": 1}


class FakeMessage:
    def __init__(self, body: bytes) -> None:
        self.body = body
        self.acked = False
        self.rejected = False
        self.nacked = False

    async def ack(self) -> None:
        self.acked = True

    async def reject(self, requeue: bool = False) -> None:
        self.rejected = True

    async def nack(self, requeue: bool = True) -> None:
        self.nacked = True


class FakeQueue:
    def __init__(self, name: str, events: list[str]) -> None:
        self.name = name
        self._events = events
        self.callback = None

    async def consume(self, callback) -> str:
        self._events.append(f"consume:{self.name}")
        self.callback = callback
        return "tag-1"


class FakeChannel:
    def __init__(self, events: list[str], queues: dict[str, FakeQueue]) -> None:
        self._events = events
        self._queues = queues
        self.closed = False

    async def declare_queue(self, name: str, *, passive: bool = False) -> FakeQueue:
        return self._queues[name]

    async def close(self) -> None:
        self.closed = True


class FakeBroker:
    def __init__(self, events: list[str]) -> None:
        self.events = events
        self.queues = {
            name: FakeQueue(name, events)
            for name in (RECOMMENDER_CATALOG_QUEUE, RECOMMENDER_INTERACTIONS_QUEUE)
        }
        self.published: list[tuple[str, str, bytes, str | None]] = []
        self.connected = asyncio.Event()
        self.connected.set()

    def channel(self) -> FakeChannel:
        return FakeChannel(self.events, self.queues)


@pytest.fixture
def patched_messaging(monkeypatch):
    events: list[str] = []
    broker = FakeBroker(events)

    async def fake_open_channel(conn, *, prefetch: int | None = None):
        return conn.channel()

    async def fake_declare_topology(_channel):
        events.append("declare_topology")

    async def fake_publish(_channel, exchange, routing_key, body, *, correlation_id=None):
        broker.published.append((exchange, routing_key, body, correlation_id))

    orig_read_state = lifecycle.read_state
    orig_update_state = lifecycle.update_state

    async def tracked_read_state(db):
        events.append("read_state")
        return await orig_read_state(db)

    async def tracked_update_state(db, section, **fields):
        if section == "recommender" and "status" in fields:
            db.recorded_states.append(str(fields["status"]))
        await orig_update_state(db, section, **fields)

    monkeypatch.setattr(lifecycle, "open_channel", fake_open_channel)
    monkeypatch.setattr(lifecycle, "declare_topology", fake_declare_topology)
    monkeypatch.setattr(lifecycle, "publish", fake_publish)
    monkeypatch.setattr(lifecycle, "read_state", tracked_read_state)
    monkeypatch.setattr(lifecycle, "update_state", tracked_update_state)
    return broker, events


async def test_cold_start_waiting_then_catalog_cleaned_to_ready(tmp_path, patched_messaging):
    broker, events = patched_messaging
    app.state.model = None
    db = FakeDatabase(
        {
            "_id": "pipeline",
            "curation": {"status": "running"},
            "catalog": {"active": "raw", "version": None},
        }
    )
    app.state.db = db
    app.state.broker = broker

    coordinator = LifecycleCoordinator(app=app, db=db, broker=broker, models_dir=tmp_path)
    await coordinator.start()
    try:
        # §4.1: declarar topología y suscribirse ANTES de leer system_state
        assert events[:4] == [
            "declare_topology",
            f"consume:{RECOMMENDER_CATALOG_QUEUE}",
            f"consume:{RECOMMENDER_INTERACTIONS_QUEUE}",
            "read_state",
        ]
        assert db.recorded_states == ["waiting"]
        assert app.state.model is None

        client = TestClient(app)
        assert client.get("/ready").status_code == 503
        assert client.get("/recommendations/users/usr_0042").status_code == 503

        envelope = Envelope[CatalogCleaned](
            message_id=uuid4(),
            type=CatalogCleaned.TYPE,
            occurred_at=datetime.now(UTC),
            producer="curator",
            correlation_id="req-clean-1",
            payload=CatalogCleaned(
                run_id="cur-20261120-1800",
                catalog_version="cur-20261120-1800",
                counts={"movies": 2, "reviews": 1},
            ),
        )
        msg = FakeMessage(envelope.model_dump_json().encode("utf-8"))
        await broker.queues[RECOMMENDER_CATALOG_QUEUE].callback(msg)

        assert msg.acked is True
        assert coordinator._executor is None
        assert db.recorded_states == ["waiting", "training", "ready"]
        assert RecommenderModel.has_artifact(tmp_path, "cur-20261120-1800")
        assert app.state.model is not None

        assert len(broker.published) == 1
        exchange, routing_key, body, corr_id = broker.published[0]
        assert exchange == EVENTS_EXCHANGE
        assert routing_key == RecommenderReady.TYPE
        assert corr_id == "req-clean-1"
        ready_msg = Envelope[RecommenderReady].model_validate_json(body)
        assert ready_msg.payload.catalog_version == "cur-20261120-1800"

        assert client.get("/ready").status_code == 200
        recs = client.get("/recommendations/users/usr_0042")
        assert recs.status_code == 200
        assert recs.json()["items"][0]["movie_id"] == "573a1390f29313caabcd0002"
        assert recs.json()["items"][0]["reason"] == "Porque valoraste alto Heat"
    finally:
        await coordinator.stop()
        app.state.model = None


async def test_startup_curation_done_without_artifact_trains_in_background(
    tmp_path, patched_messaging
):
    broker, _ = patched_messaging
    app.state.model = None
    db = FakeDatabase(
        {
            "_id": "pipeline",
            "curation": {"status": "done"},
            "catalog": {"active": "clean", "version": "cur-no-art"},
        }
    )
    app.state.db = db
    app.state.broker = broker

    coordinator = LifecycleCoordinator(app=app, db=db, broker=broker, models_dir=tmp_path)
    await coordinator.start()
    try:
        assert coordinator._training_task is not None
        await coordinator._training_task
        assert db.recorded_states == ["training", "ready"]
        assert RecommenderModel.has_artifact(tmp_path, "cur-no-art")
        assert app.state.model is not None
    finally:
        await coordinator.stop()
        app.state.model = None


async def test_warm_start_loads_existing_artifact_without_training(
    tmp_path, patched_messaging, monkeypatch
):
    broker, _ = patched_messaging
    app.state.model = None

    db_seed = FakeDatabase({"_id": "pipeline"})
    snap = await load_clean_catalog(db_seed)
    RecommenderModel.train(snap, "cur-warm-1").save(tmp_path)

    def fail_if_trained(*_args, **_kwargs):
        raise AssertionError("warm start should not retrain")

    monkeypatch.setattr(lifecycle, "train_and_save_artifact", fail_if_trained)

    db = FakeDatabase(
        {
            "_id": "pipeline",
            "curation": {"status": "done"},
            "catalog": {"active": "clean", "version": "cur-warm-1"},
        }
    )
    app.state.db = db
    app.state.broker = broker

    coordinator = LifecycleCoordinator(app=app, db=db, broker=broker, models_dir=tmp_path)
    await coordinator.start()
    try:
        assert coordinator._executor is None
        assert db.recorded_states == ["ready"]
        assert app.state.model is not None
        assert app.state.model.info.catalog_version == "cur-warm-1"
        assert len(broker.published) == 1

        client = TestClient(app)
        assert client.get("/ready").status_code == 200
        assert client.get("/model").status_code == 200
    finally:
        await coordinator.stop()
        app.state.model = None


async def test_race_catalog_cleaned_during_startup_is_not_lost(
    tmp_path, patched_messaging, monkeypatch
):
    broker, _ = patched_messaging
    app.state.model = None
    db = FakeDatabase(
        {
            "_id": "pipeline",
            "curation": {"status": "running"},
            "catalog": {"active": "raw", "version": None},
        }
    )
    app.state.db = db
    app.state.broker = broker

    orig_read_state = lifecycle.read_state
    race_msg = FakeMessage(
        Envelope[CatalogCleaned](
            message_id=uuid4(),
            type=CatalogCleaned.TYPE,
            occurred_at=datetime.now(UTC),
            producer="curator",
            correlation_id="race-1",
            payload=CatalogCleaned(
                run_id="cur-race",
                catalog_version="cur-race",
                counts={"movies": 2, "reviews": 1},
            ),
        )
        .model_dump_json()
        .encode("utf-8")
    )
    consumer_task_holder: list[asyncio.Task[None]] = []

    async def racy_read_state(target_db):
        cb = broker.queues[RECOMMENDER_CATALOG_QUEUE].callback
        consumer_task_holder.append(asyncio.create_task(cb(race_msg)))
        await asyncio.sleep(0)
        return await orig_read_state(target_db)

    monkeypatch.setattr(lifecycle, "read_state", racy_read_state)

    coordinator = LifecycleCoordinator(app=app, db=db, broker=broker, models_dir=tmp_path)
    await coordinator.start()
    try:
        await asyncio.gather(*consumer_task_holder)
        assert race_msg.acked is True
        assert "waiting" not in db.recorded_states
        assert db.recorded_states[-1] == "ready"
        assert app.state.model is not None
        assert app.state.model.info.catalog_version == "cur-race"
    finally:
        await coordinator.stop()
        app.state.model = None


async def test_unroutable_recommender_ready_does_not_fail_activation(
    tmp_path, patched_messaging, monkeypatch
):
    broker, _ = patched_messaging
    app.state.model = None

    db_seed = FakeDatabase({"_id": "pipeline"})
    snap = await load_clean_catalog(db_seed)
    RecommenderModel.train(snap, "cur-no-sub").save(tmp_path)

    async def raise_delivery_error(*_args, **_kwargs):
        raise DeliveryError(None, None)

    monkeypatch.setattr(lifecycle, "publish", raise_delivery_error)

    db = FakeDatabase(
        {
            "_id": "pipeline",
            "curation": {"status": "done"},
            "catalog": {"active": "clean", "version": "cur-no-sub"},
        }
    )
    app.state.db = db
    app.state.broker = broker

    coordinator = LifecycleCoordinator(app=app, db=db, broker=broker, models_dir=tmp_path)
    await coordinator.start()
    try:
        assert app.state.model is not None
        assert db.recorded_states == ["ready"]
    finally:
        await coordinator.stop()
        app.state.model = None


async def test_warm_start_with_corrupt_artifact_falls_back_to_training(tmp_path, patched_messaging):
    broker, _ = patched_messaging
    db_seed = FakeDatabase({"_id": "pipeline"})
    snap = await load_clean_catalog(db_seed)
    saved = RecommenderModel.train(snap, "cur-corrupt").save(tmp_path)
    for state_file in saved.glob("state*.pkl"):
        state_file.write_bytes(b"corrupted-pickle-bytes")

    db = FakeDatabase(
        {
            "_id": "pipeline",
            "curation": {"status": "done"},
            "catalog": {"active": "clean", "version": "cur-corrupt"},
        }
    )
    app.state.db = db
    app.state.broker = broker

    coordinator = LifecycleCoordinator(app=app, db=db, broker=broker, models_dir=tmp_path)
    await coordinator.start()
    try:
        assert coordinator._training_task is not None
        await coordinator._training_task
        assert db.recorded_states == ["training", "ready"]
        assert app.state.model is not None
        assert app.state.model.info.catalog_version == "cur-corrupt"
    finally:
        await coordinator.stop()


async def test_catalog_cleaned_deterministic_error_rejects_without_requeue_and_resets_state(
    tmp_path, patched_messaging, monkeypatch
):
    broker, _ = patched_messaging
    db = FakeDatabase(
        {
            "_id": "pipeline",
            "curation": {"status": "running"},
            "catalog": {"active": "raw", "version": None},
        }
    )
    app.state.db = db
    app.state.broker = broker

    async def broken_catalog(_db):
        raise ValueError("invalid document")

    monkeypatch.setattr(lifecycle, "load_clean_catalog", broken_catalog)

    coordinator = LifecycleCoordinator(
        app=app, db=db, broker=broker, models_dir=tmp_path, retry_delay_s=0.0
    )
    await coordinator.start()
    try:
        envelope = Envelope[CatalogCleaned](
            message_id=uuid4(),
            type=CatalogCleaned.TYPE,
            occurred_at=datetime.now(UTC),
            producer="curator",
            correlation_id="req-bad-data",
            payload=CatalogCleaned(
                run_id="cur-bad",
                catalog_version="cur-bad",
                counts={"movies": 1, "reviews": 0},
            ),
        )
        msg = FakeMessage(envelope.model_dump_json().encode("utf-8"))
        await broker.queues[RECOMMENDER_CATALOG_QUEUE].callback(msg)

        assert msg.rejected is True
        assert msg.nacked is False
        assert db.recorded_states == ["waiting", "training", "waiting"]
    finally:
        await coordinator.stop()


async def test_catalog_cleaned_transient_error_nacks_with_backoff(
    tmp_path, patched_messaging, monkeypatch
):
    broker, _ = patched_messaging
    db = FakeDatabase(
        {
            "_id": "pipeline",
            "curation": {"status": "running"},
            "catalog": {"active": "raw", "version": None},
        }
    )
    app.state.db = db
    app.state.broker = broker

    async def transient_failure(_db):
        raise RuntimeError("temporary mongo blip")

    sleeps: list[float] = []
    orig_sleep = asyncio.sleep

    async def fake_sleep(delay: float) -> None:
        sleeps.append(delay)
        await orig_sleep(0)

    monkeypatch.setattr(lifecycle, "load_clean_catalog", transient_failure)
    monkeypatch.setattr(lifecycle.asyncio, "sleep", fake_sleep)

    coordinator = LifecycleCoordinator(
        app=app, db=db, broker=broker, models_dir=tmp_path, retry_delay_s=1.5
    )
    await coordinator.start()
    try:
        envelope = Envelope[CatalogCleaned](
            message_id=uuid4(),
            type=CatalogCleaned.TYPE,
            occurred_at=datetime.now(UTC),
            producer="curator",
            correlation_id="req-transient",
            payload=CatalogCleaned(
                run_id="cur-retry",
                catalog_version="cur-retry",
                counts={"movies": 1, "reviews": 0},
            ),
        )
        msg = FakeMessage(envelope.model_dump_json().encode("utf-8"))
        await broker.queues[RECOMMENDER_CATALOG_QUEUE].callback(msg)

        assert msg.nacked is True
        assert msg.rejected is False
        assert sleeps == [1.5]
        assert db.recorded_states == ["waiting", "training", "waiting"]
    finally:
        await coordinator.stop()


HEAT_ID = "573a1390f29313caabcd0001"
COLLATERAL_ID = "573a1390f29313caabcd0002"


def _ready_state(version: str) -> dict:
    return {
        "_id": "pipeline",
        "curation": {"status": "done"},
        "catalog": {"active": "clean", "version": version},
    }


def _interaction_message(user_id: str, movie_id: str, rating: int) -> FakeMessage:
    envelope = Envelope[InteractionPersisted](
        message_id=uuid4(),
        type=InteractionPersisted.TYPE,
        occurred_at=datetime.now(UTC),
        producer="ingest-worker",
        correlation_id="req-vote-1",
        payload=InteractionPersisted(
            interaction_id=uuid4(), user_id=user_id, movie_id=movie_id, rating=rating, op="created"
        ),
    )
    return FakeMessage(envelope.model_dump_json().encode("utf-8"))


def _user_review(user_id: str, movie_id: str, rating: int) -> dict:
    """Lo que escribe el ingest-worker antes de publicar interaction.persisted."""
    return {
        "_id": "5a9427648b0beebeb6959999",
        "user_id": user_id,
        "user_name": "Test User",
        "movie_id": movie_id,
        "rating": rating,
        "rating_source": "user",
        "text": "Me encantó, muy recomendable.",
        "date": datetime(2026, 11, 20, tzinfo=UTC),
        "source": "user",
        "interaction_id": None,
    }


async def _warm_start(tmp_path, broker, version, *, user_reviews=(), **kwargs):
    seed = await load_clean_catalog(FakeDatabase({"_id": "pipeline"}))
    RecommenderModel.train(seed, version).save(tmp_path)
    db = FakeDatabase(_ready_state(version))
    db.reviews._docs.extend(user_reviews)
    app.state.model = None
    app.state.db = db
    app.state.broker = broker
    coordinator = LifecycleCoordinator(app=app, db=db, broker=broker, models_dir=tmp_path, **kwargs)
    await coordinator.start()
    return coordinator, db


async def test_interaction_persisted_refreshes_only_that_user(tmp_path, patched_messaging):
    broker, _ = patched_messaging
    coordinator, _ = await _warm_start(tmp_path, broker, "cur-online")
    try:
        client = TestClient(app)
        assert client.get("/recommendations/users/usr_0100").json()["fallback"] is True
        untouched = app.state.model.user_top_k["usr_0042"]

        vote = _interaction_message("usr_0100", HEAT_ID, 5)
        await broker.queues[RECOMMENDER_INTERACTIONS_QUEUE].callback(vote)

        assert vote.acked is True
        recs = client.get("/recommendations/users/usr_0100").json()
        assert recs["fallback"] is False
        assert recs["items"][0]["movie_id"] == COLLATERAL_ID
        assert recs["items"][0]["reason"] == "Porque valoraste alto Heat"
        assert app.state.model.user_top_k["usr_0042"] is untouched
    finally:
        await coordinator.stop()
        app.state.model = None


async def test_invalid_or_unknown_interactions_are_dropped(tmp_path, patched_messaging):
    broker, _ = patched_messaging
    coordinator, _ = await _warm_start(tmp_path, broker, "cur-drop")
    try:
        callback = broker.queues[RECOMMENDER_INTERACTIONS_QUEUE].callback
        unknown = _interaction_message("usr_0100", "573a1390f29313caabcd9999", 4)
        await callback(unknown)
        assert unknown.acked is True
        assert "usr_0100" not in app.state.model.user_top_k

        anon = _interaction_message("usr_0000", HEAT_ID, 5)
        await callback(anon)
        assert anon.acked is True
        assert "usr_0000" not in app.state.model.user_top_k
        assert coordinator._since_snapshot == 0

        invalid = FakeMessage(b'{"type": "interaction.persisted"}')
        await callback(invalid)
        assert invalid.rejected is True
    finally:
        await coordinator.stop()
        app.state.model = None


async def test_interaction_during_training_reaches_the_new_model(
    tmp_path, patched_messaging, monkeypatch
):
    broker, _ = patched_messaging
    app.state.model = None
    db = FakeDatabase(_ready_state("cur-replay"))
    app.state.db = db
    app.state.broker = broker

    vote = _interaction_message("usr_0100", HEAT_ID, 5)
    original_load = lifecycle.load_clean_catalog

    async def load_then_vote(target_db):
        snapshot = await original_load(target_db)
        await broker.queues[RECOMMENDER_INTERACTIONS_QUEUE].callback(vote)
        return snapshot

    monkeypatch.setattr(lifecycle, "load_clean_catalog", load_then_vote)
    coordinator = LifecycleCoordinator(app=app, db=db, broker=broker, models_dir=tmp_path)
    await coordinator.start()
    try:
        await coordinator._training_task
        assert vote.acked is True
        assert app.state.model.user_ratings["usr_0100"] == {0: 5}
        assert "usr_0100" in app.state.model.user_top_k
    finally:
        await coordinator.stop()
        app.state.model = None


async def test_periodic_retrain_swaps_the_model_without_leaving_ready(tmp_path, patched_messaging):
    broker, _ = patched_messaging
    coordinator, db = await _warm_start(tmp_path, broker, "cur-retrain", retrain_every=1)
    try:
        first = app.state.model
        db.reviews._docs.append(_user_review("usr_0100", HEAT_ID, 5))
        await broker.queues[RECOMMENDER_INTERACTIONS_QUEUE].callback(
            _interaction_message("usr_0100", HEAT_ID, 5)
        )
        for _ in range(600):
            if app.state.model is not first:
                break
            await asyncio.sleep(0.05)

        assert app.state.model is not first
        assert app.state.model.user_ratings["usr_0100"] == {0: 5}
        assert db.recorded_states == ["ready", "ready"]
        assert len(broker.published) == 2
    finally:
        await coordinator.stop()
        app.state.model = None


async def test_warm_start_reapplies_user_votes_missing_from_the_artifact(
    tmp_path, patched_messaging
):
    broker, _ = patched_messaging
    coordinator, _ = await _warm_start(
        tmp_path, broker, "cur-sync", user_reviews=[_user_review("usr_0100", HEAT_ID, 5)]
    )
    try:
        assert app.state.model.user_ratings["usr_0100"] == {0: 5}
        assert app.state.model.recommend_for_user("usr_0100", 1).fallback is False
        assert coordinator._since_snapshot == 1
    finally:
        await coordinator.stop()
        app.state.model = None


async def test_catalog_cleaned_during_periodic_retrain_discards_retrain_and_keeps_vote(
    tmp_path, patched_messaging, monkeypatch
):
    broker, _ = patched_messaging
    coordinator, db = await _warm_start(tmp_path, broker, "cur-v1", retrain_every=1)
    try:
        retrain_started = asyncio.Event()
        release_retrain = asyncio.Event()
        vote_during_cur2 = _interaction_message("usr_0200", HEAT_ID, 5)
        original_load = lifecycle.load_clean_catalog
        calls = 0

        async def staged_load(target_db):
            nonlocal calls
            calls += 1
            snapshot = await original_load(target_db)
            if calls == 1:
                retrain_started.set()
                await release_retrain.wait()
            elif calls == 2:
                await broker.queues[RECOMMENDER_INTERACTIONS_QUEUE].callback(vote_during_cur2)
            return snapshot

        monkeypatch.setattr(lifecycle, "load_clean_catalog", staged_load)

        await broker.queues[RECOMMENDER_INTERACTIONS_QUEUE].callback(
            _interaction_message("usr_0100", HEAT_ID, 5)
        )
        await asyncio.wait_for(retrain_started.wait(), timeout=5.0)

        cur2_msg = FakeMessage(
            Envelope[CatalogCleaned](
                message_id=uuid4(),
                type=CatalogCleaned.TYPE,
                occurred_at=datetime.now(UTC),
                producer="curator",
                correlation_id="req-cur2",
                payload=CatalogCleaned(
                    run_id="cur-v2", catalog_version="cur-v2", counts={"movies": 2, "reviews": 1}
                ),
            )
            .model_dump_json()
            .encode("utf-8")
        )
        cur2_task = asyncio.create_task(broker.queues[RECOMMENDER_CATALOG_QUEUE].callback(cur2_msg))
        for _ in range(100):
            if coordinator._active_version == "cur-v2":
                break
            await asyncio.sleep(0)
        assert coordinator._active_version == "cur-v2"

        release_retrain.set()
        await asyncio.wait_for(cur2_task, timeout=30.0)

        assert cur2_msg.acked is True
        assert vote_during_cur2.acked is True
        assert app.state.model.info.catalog_version == "cur-v2"
        assert app.state.model.user_ratings["usr_0200"] == {0: 5}
        assert db.recorded_states == ["ready", "training", "ready"]
    finally:
        await coordinator.stop()


async def test_warm_start_triggers_retrain_when_pending_reviews_reach_threshold(
    tmp_path, patched_messaging
):
    broker, _ = patched_messaging
    coordinator, db = await _warm_start(
        tmp_path,
        broker,
        "cur-warm-retrain",
        user_reviews=[_user_review("usr_0100", HEAT_ID, 5)],
        retrain_every=1,
    )
    try:
        first = app.state.model
        for _ in range(600):
            if app.state.model is not first:
                break
            await asyncio.sleep(0.05)

        assert app.state.model is not first
        assert db.recorded_states == ["ready", "ready"]
    finally:
        await coordinator.stop()


async def test_failed_periodic_retrain_preserves_interaction_counter(
    tmp_path, patched_messaging, monkeypatch
):
    broker, _ = patched_messaging
    coordinator, db = await _warm_start(tmp_path, broker, "cur-fail-retrain", retrain_every=2)

    async def broken_load(_db):
        raise RuntimeError("mongo blip")

    try:
        monkeypatch.setattr(lifecycle, "load_clean_catalog", broken_load)
        coordinator._since_snapshot = 2
        coordinator._active_version = "cur-fail-retrain"

        with pytest.raises(RuntimeError):
            await coordinator._train_and_activate("cur-fail-retrain", None, retrain=True)

        assert coordinator._since_snapshot == 2
        assert db.recorded_states == ["ready"]
    finally:
        await coordinator.stop()
