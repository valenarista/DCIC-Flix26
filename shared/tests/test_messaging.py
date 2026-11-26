import asyncio
from unittest.mock import AsyncMock

from dcicflix_shared.messaging import consume_queue


def test_consume_queue_declares_passively_so_the_consumer_survives_reconnects():
    queue = AsyncMock()
    channel = AsyncMock()
    channel.declare_queue.return_value = queue

    async def callback(_message):
        return None

    asyncio.run(consume_queue(channel, "ingest.interactions", callback))

    channel.declare_queue.assert_awaited_once_with("ingest.interactions", passive=True)
    queue.consume.assert_awaited_once_with(callback)
    channel.get_queue.assert_not_called()
