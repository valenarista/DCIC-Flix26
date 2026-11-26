from collections.abc import Awaitable, Callable

import aio_pika
from aio_pika import DeliveryMode, ExchangeType, Message
from aio_pika.abc import (
    AbstractIncomingMessage,
    AbstractRobustChannel,
    AbstractRobustConnection,
)
from aio_pika.exceptions import AMQPConnectionError

from dcicflix_shared.retry import retry_with_backoff

COMMANDS_EXCHANGE = "dcicflix.commands"
EVENTS_EXCHANGE = "dcicflix.events"
DLX_EXCHANGE = "dcicflix.dlx"

INGEST_QUEUE = "ingest.interactions"
INGEST_DLQ = "ingest.interactions.dlq"
RECOMMENDER_CATALOG_QUEUE = "recommender.catalog"
RECOMMENDER_INTERACTIONS_QUEUE = "recommender.interactions"

DELIVERY_LIMIT = 5
PUBLISH_TIMEOUT = 5.0


async def connect_broker(url: str) -> AbstractRobustConnection:
    """`connect_robust` reconecta solo si RabbitMQ se reinicia, pero la primera conexión
    falla si el broker todavía no está aceptando: de ahí el reintento.

    Los servicios arrancan sin esperar a que el broker esté sano (docker-compose.yml): se
    reintenta cada 1 s como máximo para conectar apenas abre, durante hasta 2 minutos para
    cubrir un cold start lento."""
    return await retry_with_backoff(
        lambda: aio_pika.connect_robust(url),
        description="RabbitMQ",
        retry_on=(AMQPConnectionError, OSError),
        attempts=120,
        max_delay=1.0,
    )


async def open_channel(
    connection: AbstractRobustConnection, *, prefetch: int | None = None
) -> AbstractRobustChannel:
    """Canal con publisher confirms: `publish` espera el ack del broker y falla si el
    mensaje no tiene a dónde ir (sin `on_return_raises` el broker lo descarta en silencio)."""
    channel = await connection.channel(publisher_confirms=True, on_return_raises=True)
    if prefetch is not None:
        await channel.set_qos(prefetch_count=prefetch)
    return channel


async def declare_topology(channel: AbstractRobustChannel) -> None:
    """Idempotente. Todo servicio la llama al arrancar: si un evento se publica antes de
    que exista la cola del consumidor, el evento se pierde (PLAN.md §4.6).

    La cola exclusiva `gateway.status.<instancia>` no está acá: la declara el gateway
    al abrir el stream SSE, porque su nombre depende de la instancia."""
    commands = await channel.declare_exchange(COMMANDS_EXCHANGE, ExchangeType.DIRECT, durable=True)
    events = await channel.declare_exchange(EVENTS_EXCHANGE, ExchangeType.TOPIC, durable=True)
    dlx = await channel.declare_exchange(DLX_EXCHANGE, ExchangeType.DIRECT, durable=True)

    async def declare_quorum_queue(name, exchange, routing_key, **arguments):
        queue = await channel.declare_queue(
            name, durable=True, arguments={"x-queue-type": "quorum", **arguments}
        )
        await queue.bind(exchange, routing_key)

    await declare_quorum_queue(
        INGEST_QUEUE,
        commands,
        "interaction.submit",
        **{"x-delivery-limit": DELIVERY_LIMIT, "x-dead-letter-exchange": DLX_EXCHANGE},
    )
    await declare_quorum_queue(INGEST_DLQ, dlx, "interaction.submit")
    await declare_quorum_queue(RECOMMENDER_CATALOG_QUEUE, events, "catalog.cleaned")
    await declare_quorum_queue(RECOMMENDER_INTERACTIONS_QUEUE, events, "interaction.persisted")


async def consume_queue(
    channel: AbstractRobustChannel,
    name: str,
    callback: Callable[[AbstractIncomingMessage], Awaitable[None]],
) -> None:
    """Suscribe `callback` a una cola que ya declaró `declare_topology`.

    El canal robusto vuelve a suscribir al reconectar solo las colas que obtuvo con
    `declare_queue`: con `get_queue(ensure=False)`, si RabbitMQ se reinicia el servicio
    sigue vivo pero sin consumidor, y los mensajes se acumulan en la cola."""
    queue = await channel.declare_queue(name, passive=True)
    await queue.consume(callback)


async def publish(
    channel: AbstractRobustChannel,
    exchange: str,
    routing_key: str,
    body: bytes,
    *,
    correlation_id: str | None = None,
) -> None:
    """Persistente y con confirm: retorna recién cuando el broker aceptó el mensaje.
    Si el broker no confirma o no hay cola que lo reciba, lanza excepción."""
    target = await channel.get_exchange(exchange, ensure=False)
    message = Message(
        body,
        delivery_mode=DeliveryMode.PERSISTENT,
        content_type="application/json",
        correlation_id=correlation_id,
    )
    await target.publish(message, routing_key, mandatory=True, timeout=PUBLISH_TIMEOUT)
