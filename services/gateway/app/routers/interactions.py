import logging
from datetime import UTC, datetime
from uuid import UUID, uuid4

from aio_pika.exceptions import AMQPError, ChannelInvalidStateError
from fastapi import APIRouter, Depends, Request
from pymongo.errors import PyMongoError

from app.errors import ApiError
from app.gating import RETRY_AFTER_SECONDS, require_feature
from app.schemas import InteractionAccepted, InteractionRequest, InteractionStatus
from dcicflix_shared.contracts.messages import Envelope, InteractionSubmit
from dcicflix_shared.logging import correlation_id_var
from dcicflix_shared.messaging import COMMANDS_EXCHANGE, publish

PRODUCER = "gateway"

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/interactions", tags=["interactions"])


@router.post(
    "",
    status_code=202,
    dependencies=[
        Depends(
            require_feature(
                "interactions", "Los votos se habilitan cuando el catálogo y el modelo están listos"
            )
        )
    ],
)
async def submit_interaction(request: Request, body: InteractionRequest) -> InteractionAccepted:
    """Responde 202 recién cuando el broker confirma el mensaje; el worker lo persiste
    después. El resultado se consulta en `GET /api/interactions/{id}`."""
    interaction_id = uuid4()
    correlation_id = correlation_id_var.get()
    envelope = Envelope[InteractionSubmit](
        message_id=interaction_id,
        type=InteractionSubmit.TYPE,
        occurred_at=datetime.now(UTC),
        producer=PRODUCER,
        correlation_id=correlation_id,
        payload=InteractionSubmit(interaction_id=interaction_id, **body.model_dump()),
    )
    try:
        await publish(
            request.app.state.channel,
            COMMANDS_EXCHANGE,
            InteractionSubmit.TYPE,
            envelope.model_dump_json().encode(),
            correlation_id=correlation_id,
        )
    # ChannelInvalidStateError es un RuntimeError: es lo que sale con el broker caído.
    except (AMQPError, ChannelInvalidStateError, TimeoutError, OSError) as exc:
        logger.exception("interaction %s not confirmed by the broker", interaction_id)
        raise ApiError(
            503,
            "BROKER_UNAVAILABLE",
            "No se pudo registrar el voto, intentá de nuevo en unos segundos",
            headers={"Retry-After": RETRY_AFTER_SECONDS},
        ) from exc
    return InteractionAccepted(interaction_id=str(interaction_id))


@router.get("/{interaction_id}")
async def get_interaction(request: Request, interaction_id: UUID) -> InteractionStatus:
    """Sin entrada en `interaction_log` el voto sigue en la cola: no se distingue de un
    id que nunca existió."""
    try:
        entry = await request.app.state.db.interaction_log.find_one({"_id": str(interaction_id)})
    except PyMongoError as exc:
        raise ApiError(503, "STATE_UNAVAILABLE", "No se pudo consultar el estado del voto") from exc
    if entry is None:
        return InteractionStatus(interaction_id=str(interaction_id), status="pending")
    return InteractionStatus(
        interaction_id=str(interaction_id), status=entry["status"], reason=entry.get("reason")
    )
