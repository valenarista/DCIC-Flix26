from __future__ import annotations

import asyncio
import contextlib
import logging
import multiprocessing
import pickle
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

from app.catalog import load_clean_catalog
from app.model import RecommenderModel, train_and_save_artifact
from dcicflix_shared.contracts.messages import CatalogCleaned, Envelope, RecommenderReady
from dcicflix_shared.logging import correlation_id_var
from dcicflix_shared.messaging import (
    EVENTS_EXCHANGE,
    RECOMMENDER_CATALOG_QUEUE,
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
    """Orquesta arranque cold/warm y consumo de `catalog.cleaned` (PLAN.md §4.1, §4.5)."""

    def __init__(
        self,
        *,
        app: FastAPI,
        db: AsyncDatabase,
        broker: AbstractRobustConnection,
        models_dir: Path,
        service_name: str = "recommender",
        retry_delay_s: float = RETRY_DELAY_S,
    ) -> None:
        self._app = app
        self._db = db
        self._broker = broker
        self._models_dir = models_dir
        self._service_name = service_name
        self._retry_delay_s = retry_delay_s

        self._lock = asyncio.Lock()
        self._training_slot = asyncio.Lock()
        self._active_version: str | None = None
        self._ready_version: str | None = None
        self._training_task: asyncio.Task[None] | None = None
        self._consume_channel: AbstractRobustChannel | None = None
        self._publish_channel: AbstractRobustChannel | None = None
        self._executor: ProcessPoolExecutor | None = None

    async def start(self) -> None:
        # Orden obligatorio (§4.1): declarar topología, suscribirse y recién después leer estado.
        self._consume_channel = await open_channel(self._broker, prefetch=1)
        self._publish_channel = await open_channel(self._broker)
        await declare_topology(self._consume_channel)

        catalog_queue = await self._consume_channel.get_queue(
            RECOMMENDER_CATALOG_QUEUE, ensure=False
        )
        await catalog_queue.consume(self._on_catalog_message)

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
                    await self._activate_model(model, correlation_id=None)
                    logger.info("warm start loaded model %s", model.info.model_version)
                    return

            task = self._start_training_locked(catalog_version, correlation_id=None)
        task.add_done_callback(_log_background_failure)

    def _start_training_locked(
        self, catalog_version: str, correlation_id: str | None
    ) -> asyncio.Task[None]:
        self._active_version = catalog_version
        task = asyncio.create_task(self._train_and_activate(catalog_version, correlation_id))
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

    async def _train_and_activate(self, catalog_version: str, correlation_id: str | None) -> None:
        token = correlation_id_var.set(correlation_id)
        try:
            async with self._training_slot:
                if self._active_version != catalog_version:
                    logger.info("skipping superseded training for catalog %s", catalog_version)
                    return
                await update_state(
                    self._db,
                    "recommender",
                    status="training",
                    catalog_version=catalog_version,
                )
                logger.info("training started for catalog %s", catalog_version)
                catalog = await load_clean_catalog(self._db)

                if self._executor is None:
                    self._executor = ProcessPoolExecutor(
                        max_workers=1, mp_context=multiprocessing.get_context("spawn")
                    )
                loop = asyncio.get_running_loop()
                artifact_path = await loop.run_in_executor(
                    self._executor,
                    train_and_save_artifact,
                    catalog,
                    catalog_version,
                    str(self._models_dir),
                )

                model = await asyncio.to_thread(RecommenderModel.load, Path(artifact_path))
                async with self._lock:
                    if self._active_version != catalog_version:
                        logger.info("discarding training of superseded catalog %s", catalog_version)
                        return
                    await self._activate_model(model, correlation_id=correlation_id)
                logger.info("training completed: %s", model.info.model_version)
        except Exception:
            if self._app.state.model is None and self._active_version == catalog_version:
                try:
                    await update_state(self._db, "recommender", status="waiting")
                except PyMongoError:
                    logger.warning("failed resetting recommender state to waiting", exc_info=True)
            raise
        finally:
            async with self._lock:
                if self._active_version == catalog_version:
                    self._active_version = None
                    self._training_task = None
            correlation_id_var.reset(token)

    async def _activate_model(self, model: RecommenderModel, *, correlation_id: str | None) -> None:
        # Swap atómico de referencia en memoria antes de anunciar disponibilidad.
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
        if self._training_task is not None and not self._training_task.done():
            self._training_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._training_task
        if self._consume_channel is not None:
            await self._consume_channel.close()
        if self._publish_channel is not None:
            await self._publish_channel.close()
        if self._executor is not None:
            self._executor.shutdown(wait=False, cancel_futures=True)


def _log_background_failure(task: asyncio.Task[None]) -> None:
    """Para entrenamientos que nadie espera (arranque)."""
    if not task.cancelled() and task.exception() is not None:
        logger.error("background training failed", exc_info=task.exception())
