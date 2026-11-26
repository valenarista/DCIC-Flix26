from datetime import UTC, datetime
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.handlers import interactions
from app.handlers.interactions import InteractionHandler
from app.store import UpsertOutcome
from dcicflix_shared.contracts.messages import Envelope, InteractionPersisted, InteractionSubmit
from dcicflix_shared.state import SystemState

pytestmark = pytest.mark.anyio

MOVIE_ID = "573a1390f29313caabcd4135"


def make_envelope() -> Envelope[InteractionSubmit]:
    interaction_id = uuid4()
    return Envelope[InteractionSubmit](
        message_id=interaction_id,
        type=InteractionSubmit.TYPE,
        occurred_at=datetime(2026, 11, 24, 18, 31, 2, 123456, tzinfo=UTC),
        producer="gateway",
        correlation_id="req-1",
        payload=InteractionSubmit(
            interaction_id=interaction_id,
            user_id="usr_0042",
            movie_id=MOVIE_ID,
            rating=4,
            text="Gran película, el final me sorprendió.",
        ),
    )


def make_message(body: bytes) -> AsyncMock:
    message = AsyncMock()
    message.body = body
    return message


@pytest.fixture
def store(monkeypatch):
    """Reemplaza la capa de Mongo: acá se prueba la decisión ack/reject/nack."""
    fakes = {
        "movie_exists": AsyncMock(return_value=True),
        "find_user_name": AsyncMock(return_value="Ana"),
        "upsert_review": AsyncMock(return_value=UpsertOutcome.CREATED),
        "record_result": AsyncMock(),
        "publish": AsyncMock(),
        "read_state": AsyncMock(return_value=SystemState()),
    }
    for name, fake in fakes.items():
        monkeypatch.setattr(interactions, name, fake)
    return fakes


@pytest.fixture
def handler():
    return InteractionHandler(
        AsyncMock(),
        AsyncMock(),
        service_name="ingest-worker",
        retry_delay_s=0,
        curation_poll_s=0,
    )


async def test_valid_message_is_stored_published_and_acked(handler, store):
    message = make_message(make_envelope().model_dump_json().encode())

    await handler(message)

    message.ack.assert_awaited_once()
    store["upsert_review"].assert_awaited_once()
    status = store["record_result"].await_args.args[2]
    assert status == "persisted"
    body = store["publish"].await_args.args[3]
    event = Envelope[InteractionPersisted].model_validate_json(body)
    assert event.payload.op == "created"
    assert event.correlation_id == "req-1"


async def test_occurred_at_is_truncated_to_milliseconds(handler, store):
    await handler(make_message(make_envelope().model_dump_json().encode()))

    occurred_at = store["upsert_review"].await_args.args[2]
    assert occurred_at.microsecond == 123000


async def test_malformed_message_goes_to_dead_letter(handler, store):
    message = make_message(b"no es json")

    await handler(message)

    message.reject.assert_awaited_once_with(requeue=False)
    message.ack.assert_not_awaited()
    store["upsert_review"].assert_not_awaited()


async def test_out_of_range_rating_goes_to_dead_letter(handler, store):
    body = make_envelope().model_dump_json().replace('"rating":4', '"rating":9')
    message = make_message(body.encode())

    await handler(message)

    message.reject.assert_awaited_once_with(requeue=False)


@pytest.mark.parametrize(
    ("missing", "reason"),
    [("movie_exists", "UNKNOWN_MOVIE"), ("find_user_name", "UNKNOWN_USER")],
)
async def test_unknown_movie_or_user_is_logged_and_dead_lettered(handler, store, missing, reason):
    store[missing].return_value = False if missing == "movie_exists" else None
    message = make_message(make_envelope().model_dump_json().encode())

    await handler(message)

    message.reject.assert_awaited_once_with(requeue=False)
    assert store["record_result"].await_args.args[2] == "rejected"
    assert store["record_result"].await_args.kwargs["reason"] == reason
    store["upsert_review"].assert_not_awaited()


async def test_superseded_vote_is_acked_without_event(handler, store):
    store["upsert_review"].return_value = UpsertOutcome.SUPERSEDED
    message = make_message(make_envelope().model_dump_json().encode())

    await handler(message)

    message.ack.assert_awaited_once()
    store["publish"].assert_not_awaited()
    assert store["record_result"].await_args.kwargs["reason"] == "SUPERSEDED"


async def test_redelivery_republishes_the_event_as_update(handler, store):
    store["upsert_review"].return_value = UpsertOutcome.REDELIVERED
    message = make_message(make_envelope().model_dump_json().encode())

    await handler(message)

    event = Envelope[InteractionPersisted].model_validate_json(store["publish"].await_args.args[3])
    assert event.payload.op == "updated"
    message.ack.assert_awaited_once()


@pytest.mark.parametrize("failing", ["upsert_review", "publish"])
async def test_transient_failure_requeues_without_ack(handler, store, failing):
    store[failing].side_effect = ConnectionError("mongo caído")
    message = make_message(make_envelope().model_dump_json().encode())

    await handler(message)

    message.nack.assert_awaited_once_with(requeue=True)
    message.ack.assert_not_awaited()


def state_with_curation(status: str) -> SystemState:
    return SystemState.model_validate({"curation": {"status": status}})


async def test_vote_waits_while_curation_runs(handler, store):
    store["read_state"].side_effect = [
        state_with_curation("running"),
        state_with_curation("running"),
        state_with_curation("done"),
    ]
    message = make_message(make_envelope().model_dump_json().encode())

    await handler(message)

    assert store["read_state"].await_count == 3
    store["upsert_review"].assert_awaited_once()
    message.ack.assert_awaited_once()


async def test_failed_curation_does_not_hold_votes(handler, store):
    store["read_state"].return_value = state_with_curation("failed")
    message = make_message(make_envelope().model_dump_json().encode())

    await handler(message)

    store["upsert_review"].assert_awaited_once()
    message.ack.assert_awaited_once()
