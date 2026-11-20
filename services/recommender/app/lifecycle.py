from __future__ import annotations

import asyncio
import contextlib
import logging
import multiprocessing
import pickle
import time
from concurrent.futures import ProcessPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from aio_pika.abc import AbstractIncomingMessage, AbstractRobustChannel, AbstractRobustConnection
from aio_pika.exceptions import DeliveryError
from fastapi import FastAPI
from pydantic import ValidationError
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import PyMongoError

from app.catalog import load_clean_catalog, load_user_reviews
from app.model import RecommenderModel, train_and_save_artifact
from dcicflix_shared.contracts.messages import (
    CatalogCleaned,
    Envelope,
    InteractionPersisted,
    RecommenderReady,
)
from dcicflix_shared.logging import correlation_id_var
from dcicflix_shared.messaging import (
    EVENTS_EXCHANGE,
    RECOMMENDER_CATALOG_QUEUE,
    RECOMMENDER_INTERACTIONS_QUEUE,
    declare_topology,
    open_channel,
    publish,
)
from dcicflix_shared.state import read_state, update_state

RETRY_DELAY_S = 2.0
CORRUPT_ARTIFACT_ERRORS = (
    OSError,
    ValueError,
    KeyError,
    pickle.UnpicklingError,
    EOFError,
    AttributeError,
)
DETERMINISTIC_CATALOG_ERRORS = (ValidationError, ValueError, KeyError)

logger = logging.getLogger(__name__)


class LifecycleCoordinator:
    """Orquesta arranque cold/warm, `catalog.cleaned` y la actualización online con
    `interaction.persisted` (PLAN.md §4.1, §4.5, §7.5)."""

    def __init__(
        self,
        *,
        app: FastAPI,
        db: AsyncDatabase,
        broker: AbstractRobustConnection,
        models_dir: Path,
        service_name: str = "recommender",
        retry_delay_s: float = RETRY_DELAY_S,
        retrain_every: int = 100,
        retrain_interval_s: float = 1800.0,
    ) -> None:
        self._app = app
        self._db = db
        self._broker = broker
        self._models_dir = models_dir
        self._service_name = service_name
        self._retry_delay_s = retry_delay_s
        self._retrain_every = retrain_every
        self._retrain_interval_s = retrain_interval_s

        self._lock = asyncio.Lock()
        self._training_slot = asyncio.Lock()
        self._active_version: str | None = None
        self._ready_version: str | None = None
        self._training_task: asyncio.Task[None] | None = None
        self._consume_channel: AbstractRobustChannel | None = None
        self._publish_channel: AbstractRobustChannel | None = None
        self._executor: ProcessPoolExecutor | None = None
        self._training_slot = asyncio.Lock()

        # Serializa los fold-in y el swap de modelo: una interacción nunca se aplica a
        # medias entre el modelo viejo y el nuevo. Mientras no hay modelo cargado (o se
        # está entrenando uno) las interacciones se guardan para reaplicarlas al swap.
        self._online_lock = asyncio.Lock()
        self._replay: list[InteractionPersisted] | None = []
        self._since_snapshot = 0
        self._snapshot_at = time.monotonic()
        self._retrain_wakeup = asyncio.Event()
        self._retrain_task: asyncio.Task[None] | None = None

    async def start(self) -> None:
        # Orden obligatorio (§4.1): declarar topología, suscribirse y recién después leer estado.
        self._consume_channel = await open_channel(self._broker, prefetch=1)
        self._publish_channel = await open_channel(self._broker)
        await declare_topology(self._consume_channel)

        catalog_queue = await self._consume_channel.get_queue(
            RECOMMENDER_CATALOG_QUEUE, ensure=False
        )
        await catalog_queue.consume(self._on_catalog_message)
        interactions_queue = await self._consume_channel.get_queue(
            RECOMMENDER_INTERACTIONS_QUEUE, ensure=False
        )
        await interactions_queue.consume(self._on_interaction_message)
        self._retrain_task = asyncio.create_task(self._retrain_loop())

        state = await read_state(self._db)
        curation_ready = (
            state.curation.status == "done"
            and state.catalog.active == "clean"
            and bool(state.catalog.version)
        )

        async with self._lock:
            if self._active_version is not None or self._ready_version is not None:
                return
            if not curation_ready or state.catalog.version is None:
                await update_state(self._db, "recommender", status="waiting")
                logger.info("waiting for catalog.cleaned")
                return

            catalog_version = state.catalog.version
            if RecommenderModel.has_artifact(self._models_dir, catalog_version):
                artifact_path = RecommenderModel.artifact_dir(self._models_dir, catalog_version)
                try:
                    model = await asyncio.to_thread(RecommenderModel.load, artifact_path)
                except CORRUPT_ARTIFACT_ERRORS:
                    # Un artefacto roto no debe dejar al servicio en crash-loop (§4.5).
                    logger.warning(
                        "corrupt artifact at %s, retraining", artifact_path, exc_info=True
                    )
                else:
                    await self._sync_user_reviews(model)
                    await self._activate_model(model, correlation_id=None)
                    if self._since_snapshot >= self._retrain_every:
                        self._retrain_wakeup.set()
                    logger.info("warm start loaded model %s", model.info.model_version)
                    return

            task = self._start_training_locked(catalog_version, correlation_id=None)
        task.add_done_callback(_log_background_failure)

    def _start_training_locked(
        self, catalog_version: str, correlation_id: str | None, *, retrain: bool = False
    ) -> asyncio.Task[None]:
        self._active_version = catalog_version
        task = asyncio.create_task(
            self._train_and_activate(catalog_version, correlation_id, retrain=retrain)
        )
        self._training_task = task
        return task

    async def _on_catalog_message(self, message: AbstractIncomingMessage) -> None:
        try:
            envelope = Envelope[CatalogCleaned].model_validate_json(message.body)
        except (ValidationError, ValueError):
            logger.exception("invalid catalog.cleaned message rejected")
            await message.reject(requeue=False)
            return

        catalog_version = envelope.payload.catalog_version
        token = correlation_id_var.set(envelope.correlation_id)
        try:
            async with self._lock:
                if self._ready_version == catalog_version:
                    await message.ack()
                    return
                if self._active_version == catalog_version and self._training_task is not None:
                    task = self._training_task
                else:
                    task = self._start_training_locked(catalog_version, envelope.correlation_id)

            await task
            await message.ack()
        except asyncio.CancelledError:
            raise
        except DETERMINISTIC_CATALOG_ERRORS:
            # recommender.catalog no tiene DLX: reencolar un error de datos lo repetiría sin fin.
            logger.exception(
                "deterministic error processing catalog.cleaned for %s", catalog_version
            )
            await message.reject(requeue=False)
        except Exception:
            logger.exception("failed processing catalog.cleaned for %s", catalog_version)
            if self._retry_delay_s > 0:
                await asyncio.sleep(self._retry_delay_s)
            await message.nack(requeue=True)
        finally:
            correlation_id_var.reset(token)

    async def _on_interaction_message(self, message: AbstractIncomingMessage) -> None:
        try:
            envelope = Envelope[InteractionPersisted].model_validate_json(message.body)
        except (ValidationError, ValueError):
            logger.exception("invalid interaction.persisted message rejected")
            await message.reject(requeue=False)
            return

        interaction = envelope.payload
        token = correlation_id_var.set(envelope.correlation_id)
        try:
            await self._apply_interaction(interaction)
        except asyncio.CancelledError:
            raise
        except Exception:
            # El voto ya está en Mongo y el próximo reentrenamiento lo incorpora;
            # reencolar un error determinista solo lo repetiría para siempre.
            logger.exception("fold-in failed for interaction %s", interaction.interaction_id)
        finally:
            correlation_id_var.reset(token)
        await message.ack()

    async def _apply_interaction(self, interaction: InteractionPersisted) -> None:
        async with self._online_lock:
            if self._replay is not None:
                self._replay.append(interaction)
            model: RecommenderModel | None = self._app.state.model
            if model is None:
                self._since_snapshot += 1
            else:
                applied = await asyncio.to_thread(
                    model.apply_interaction,
                    interaction.user_id,
                    interaction.movie_id,
                    interaction.rating,
                )
                if applied:
                    self._since_snapshot += 1
                    logger.info("recommendations refreshed for %s", interaction.user_id)
                else:
                    logger.warning("interaction ignored for movie %s", interaction.movie_id)
        if self._since_snapshot >= self._retrain_every:
            self._retrain_wakeup.set()

    async def _sync_user_reviews(self, model: RecommenderModel) -> None:
        """El artefacto no trae los votos posteriores a su entrenamiento: en un warm
        start se reaplican los que difieren de lo que el modelo ya conoce."""
        pending = 0
        for review in await load_user_reviews(self._db):
            idx = model.id_to_idx.get(review.movie_id)
            if idx is None or model.user_ratings.get(review.user_id, {}).get(idx) == review.rating:
                continue
            await asyncio.to_thread(
                model.apply_interaction, review.user_id, review.movie_id, review.rating
            )
            pending += 1
        if pending:
            self._since_snapshot += pending
            logger.info("warm start re-applied %d user reviews", pending)

    async def _retrain_loop(self) -> None:
        while True:
            remaining = self._retrain_interval_s - (time.monotonic() - self._snapshot_at)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._retrain_wakeup.wait(), timeout=max(remaining, 1.0))
            self._retrain_wakeup.clear()
            if self._since_snapshot == 0:
                continue
            due = (
                self._since_snapshot >= self._retrain_every
                or time.monotonic() - self._snapshot_at >= self._retrain_interval_s
            )
            async with self._lock:
                if not due or self._training_task is not None or self._ready_version is None:
                    continue
                logger.info("periodic retrain after %d interactions", self._since_snapshot)
                task = self._start_training_locked(
                    self._ready_version, correlation_id=None, retrain=True
                )
            task.add_done_callback(_log_background_failure)

    def _is_superseded(self, catalog_version: str, *, retrain: bool) -> bool:
        if self._active_version != catalog_version:
            return True
        return retrain and self._ready_version != catalog_version

    async def _train_and_activate(
        self, catalog_version: str, correlation_id: str | None, *, retrain: bool
    ) -> None:
        token = correlation_id_var.set(correlation_id)
        prev_since_snapshot = 0
        snapshot_taken = False
        try:
            # Serializa snapshot, entrenamiento y swap: una sola corrida toca _replay por
            # vez, y cada subproceso se libera apenas termina (~260 MiB de RSS pico).
            async with self._training_slot:
                try:
                    if self._is_superseded(catalog_version, retrain=retrain):
                        logger.info("skipping superseded training for catalog %s", catalog_version)
                        return
                    # En un reentrenamiento el modelo vigente sigue sirviendo: el estado queda
                    # en ready para que el gateway no vuelva a INDEXING.
                    if not retrain:
                        await update_state(
                            self._db,
                            "recommender",
                            status="training",
                            catalog_version=catalog_version,
                        )
                    logger.info("training started for catalog %s", catalog_version)
                    async with self._online_lock:
                        prev_since_snapshot = self._since_snapshot
                        self._replay = []
                        self._since_snapshot = 0
                        self._snapshot_at = time.monotonic()
                        snapshot_taken = True
                    catalog = await load_clean_catalog(self._db)

                    self._executor = ProcessPoolExecutor(
                        max_workers=1, mp_context=multiprocessing.get_context("spawn")
                    )
                    try:
                        artifact_path = await asyncio.get_running_loop().run_in_executor(
                            self._executor,
                            train_and_save_artifact,
                            catalog,
                            catalog_version,
                            str(self._models_dir),
                        )
                    finally:
                        self._executor.shutdown(wait=False)
                        self._executor = None

                    model = await asyncio.to_thread(RecommenderModel.load, Path(artifact_path))
                    async with self._lock:
                        if self._is_superseded(catalog_version, retrain=retrain):
                            logger.info(
                                "discarding training of superseded catalog %s", catalog_version
                            )
                            async with self._online_lock:
                                self._replay = None
                            return
                        await self._activate_model(model, correlation_id=correlation_id)
                    logger.info("training completed: %s", model.info.model_version)
                except Exception:
                    if snapshot_taken:
                        async with self._online_lock:
                            if retrain:
                                self._since_snapshot += prev_since_snapshot
                            if self._app.state.model is not None:
                                self._replay = None
                    if (
                        not retrain
                        and self._app.state.model is None
                        and self._active_version == catalog_version
                    ):
                        try:
                            await update_state(self._db, "recommender", status="waiting")
                        except PyMongoError:
                            logger.warning(
                                "failed resetting recommender state to waiting", exc_info=True
                            )
                    raise
        finally:
            async with self._lock:
                if self._active_version == catalog_version:
                    self._active_version = None
                    self._training_task = None
            correlation_id_var.reset(token)

    async def _activate_model(self, model: RecommenderModel, *, correlation_id: str | None) -> None:
        # Las interacciones que llegaron mientras se entrenaba se aplican al modelo nuevo
        # antes del swap atómico, y recién después se anuncia la disponibilidad.
        async with self._online_lock:
            pending, self._replay = self._replay or [], None
            for interaction in pending:
                await asyncio.to_thread(
                    model.apply_interaction,
                    interaction.user_id,
                    interaction.movie_id,
                    interaction.rating,
                )
            self._app.state.model = model
        self._ready_version = model.info.catalog_version
        await update_state(
            self._db,
            "recommender",
            status="ready",
            model_version=model.info.model_version,
            catalog_version=model.info.catalog_version,
            trained_at=model.info.trained_at,
        )
        await self._publish_ready(model, correlation_id=correlation_id)

    async def _publish_ready(self, model: RecommenderModel, *, correlation_id: str | None) -> None:
        if self._publish_channel is None:
            return
        envelope = Envelope[RecommenderReady](
            message_id=uuid4(),
            type=RecommenderReady.TYPE,
            occurred_at=datetime.now(UTC),
            producer=self._service_name,
            correlation_id=correlation_id,
            payload=RecommenderReady(
                model_version=model.info.model_version,
                catalog_version=model.info.catalog_version,
                trained_at=model.info.trained_at,
                metrics=model.info.metrics,
            ),
        )
        try:
            await publish(
                self._publish_channel,
                EVENTS_EXCHANGE,
                RecommenderReady.TYPE,
                envelope.model_dump_json().encode("utf-8"),
                correlation_id=correlation_id,
            )
        except DeliveryError:
            # shared.messaging usa mandatory=True; si el gateway aún no abrió su cola SSE
            # el broker devuelve el evento aunque system_state ya refleje ready.
            logger.warning("no active subscriber for recommender.ready event")

    async def stop(self) -> None:
        for task in (self._retrain_task, self._training_task):
            if task is not None and not task.done():
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
        if self._consume_channel is not None:
            await self._consume_channel.close()
        if self._publish_channel is not None:
            await self._publish_channel.close()
        if self._executor is not None:
            self._executor.shutdown(wait=False, cancel_futures=True)


def _log_background_failure(task: asyncio.Task[None]) -> None:
    """Para entrenamientos que nadie espera (arranque y periódicos)."""
    if not task.cancelled() and task.exception() is not None:
        logger.error("background training failed", exc_info=task.exception())
