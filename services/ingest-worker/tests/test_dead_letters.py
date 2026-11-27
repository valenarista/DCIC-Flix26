import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.dead_letters import check_dead_letters

pytestmark = pytest.mark.anyio


def dead_letter_queue(count: int) -> AsyncMock:
    queue = AsyncMock()
    queue.name = "ingest.interactions.dlq"
    queue.declare.return_value = SimpleNamespace(message_count=count)
    return queue


async def test_warns_when_messages_reach_the_dead_letter_queue(caplog):
    with caplog.at_level(logging.INFO, logger="app.dead_letters"):
        count = await check_dead_letters(dead_letter_queue(3), previous=0)

    assert count == 3
    assert [(r.levelno, r.getMessage()) for r in caplog.records] == [
        (logging.WARNING, "dead-letter queue ingest.interactions.dlq has 3 messages")
    ]


async def test_stays_quiet_while_the_count_does_not_change(caplog):
    with caplog.at_level(logging.INFO, logger="app.dead_letters"):
        await check_dead_letters(dead_letter_queue(3), previous=3)
        await check_dead_letters(dead_letter_queue(0), previous=0)

    assert caplog.records == []


async def test_reports_when_the_dead_letter_queue_is_emptied(caplog):
    with caplog.at_level(logging.INFO, logger="app.dead_letters"):
        count = await check_dead_letters(dead_letter_queue(0), previous=3)

    assert count == 0
    assert caplog.records[0].getMessage() == "dead-letter queue ingest.interactions.dlq is empty"
