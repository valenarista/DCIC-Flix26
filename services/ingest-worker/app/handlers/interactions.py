import asyncio
import logging
from datetime import UTC, datetime
from uuid import uuid4

from aio_pika.abc import AbstractIncomingMessage, AbstractRobustChannel
from pydantic import ValidationError
from pymongo.asynchronous.database import AsyncDatabase

from app.store import (
    UpsertOutcome,
    find_user_name,
    movie_exists,
    record_result,
    upsert_review,
)
from dcicflix_shared.contracts.messages import Envelope, InteractionPersisted, InteractionSubmit
from dcicflix_shared.logging import correlation_id_var
from dcicflix_shared.messaging import EVENTS_EXCHANGE, publish
from dcicflix_shared.state import read_state

logger = logging.getLogger(__name__)


class InteractionHandler:
    """Consume `interaction.submit`. El ack va al final, después de guardar y de publicar
    `interaction.persisted`: si el proceso muere antes, el broker reentrega y el upsert
    idempotente evita duplicar el voto."""

    def __init__(
        self,
        db: AsyncDatabase,
        channel: AbstractRobustChannel,
        *,
        service_name: str,
        retry_delay_s: float,
        curation_poll_s: float,
    ) -> None:
        self._db = db
        self._channel = channel
        self._service_name = service_name
        self._retry_delay_s = retry_delay_s
        self._curation_poll_s = curation_poll_s
        self._holding = False

    async def __call__(self, message: AbstractIncomingMessage) -> None:
        try:
            envelope = Envelope[InteractionSubmit].model_validate_json(message.body)
        except (ValidationError, ValueError):
            logger.exception("invalid interaction.submit message rejected")
            await message.reject(requeue=False)
            return

        token = correlation_id_var.set(envelope.correlation_id)
        try:
            await self._wait_for_curation()
            rejection = await self._process(envelope)
            if rejection:
                # Sin requeue, la cola la manda a la DLQ (dead-letter hacia dcicflix.dlx).
                await message.reject(requeue=False)
            else:
                await message.ack()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("failed processing interaction %s", envelope.payload.interaction_id)
            await asyncio.sleep(self._retry_delay_s)
            await message.nack(requeue=True)
        finally:
            correlation_id_var.reset(token)

    async def _wait_for_curation(self) -> None:
        """Una curación nueva copia los votos `source: user` al catálogo nuevo justo antes de
        reemplazar `reviews`: un voto escrito entre esa lectura y el rename se perdería. El
        gateway no acepta votos durante la curación, así que solo esperan los que ya estaban
        en la cola; sin ack, siguen en el broker si el worker se reinicia."""
        while (await read_state(self._db)).curation.status == "running":
            if not self._holding:
                self._holding = True
                logger.info("curation running: holding interactions until it finishes")
            await asyncio.sleep(self._curation_poll_s)
        if self._holding:
            self._holding = False
            logger.info("curation finished: resuming interactions")

    async def _process(self, envelope: Envelope[InteractionSubmit]) -> str | None:
        """Devuelve el motivo si la interacción se rechaza, o None si quedó persistida."""
        submit = envelope.payload
        if not await movie_exists(self._db, submit.movie_id):
            return await self._reject(submit, "UNKNOWN_MOVIE")
        user_name = await find_user_name(self._db, submit.user_id)
        if user_name is None:
            return await self._reject(submit, "UNKNOWN_USER")

        # Mongo guarda milisegundos: sin truncar, una reentrega parecería más nueva que
        # el voto que ella misma escribió.
        occurred_at = envelope.occurred_at.replace(
            microsecond=envelope.occurred_at.microsecond // 1000 * 1000
        )
        outcome = await upsert_review(self._db, submit, occurred_at, user_name)
        superseded = outcome is UpsertOutcome.SUPERSEDED
        await record_result(
            self._db, submit, "persisted", reason="SUPERSEDED" if superseded else None
        )
        if superseded:
            logger.info("interaction %s superseded by a newer vote", submit.interaction_id)
        else:
            await self._publish_persisted(envelope, outcome)
            logger.info("interaction %s persisted (%s)", submit.interaction_id, outcome.value)
        return None

    async def _reject(self, submit: InteractionSubmit, reason: str) -> str:
        await record_result(self._db, submit, "rejected", reason=reason)
        logger.warning("interaction %s rejected: %s", submit.interaction_id, reason)
        return reason

    async def _publish_persisted(
        self, envelope: Envelope[InteractionSubmit], outcome: UpsertOutcome
    ) -> None:
        submit = envelope.payload
        event = Envelope[InteractionPersisted](
            message_id=uuid4(),
            type=InteractionPersisted.TYPE,
            occurred_at=datetime.now(UTC),
            producer=self._service_name,
            correlation_id=envelope.correlation_id,
            payload=InteractionPersisted(
                interaction_id=submit.interaction_id,
                user_id=submit.user_id,
                movie_id=submit.movie_id,
                rating=submit.rating,
                op="created" if outcome is UpsertOutcome.CREATED else "updated",
            ),
        )
        await publish(
            self._channel,
            EVENTS_EXCHANGE,
            InteractionPersisted.TYPE,
            event.model_dump_json().encode(),
            correlation_id=envelope.correlation_id,
        )
