"""Una corrida completa: lee el crudo, corre el pipeline, publica el catálogo y deja
`system_state` y `audit_runs` al día (PLAN.md §6.1)."""

import inspect
import logging
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from uuid import uuid4

from pymongo.asynchronous.database import AsyncDatabase

from app.imputation import Imputer
from app.pipeline import (
    RULES_VERSION,
    Audit,
    CleanCatalog,
    clean_movies,
    clean_reviews,
    diagnose,
    keep_user_reviews,
    validate,
)
from app.publication import publish_collections
from dcicflix_shared.contracts.documents import AuditRun
from dcicflix_shared.contracts.messages import CatalogCleaned, Envelope
from dcicflix_shared.logging import correlation_id_var
from dcicflix_shared.messaging import EVENTS_EXCHANGE, publish
from dcicflix_shared.state import Progress, update_state

logger = logging.getLogger(__name__)


class Run:
    def __init__(self, db: AsyncDatabase, now: datetime) -> None:
        self.db = db
        self.record = AuditRun(
            run_id=f"cur-{now:%Y%m%d-%H%M%S}",
            rules_version=RULES_VERSION,
            status="running",
            started_at=now,
        )

    async def step[T](self, name: str, work: Callable[[], T | Awaitable[T]]) -> T:
        """Las reglas son CPU pura y tardan segundos: corren en el loop sin problema,
        porque el curator no atiende nada más mientras tanto. L01 es la única asíncrona."""
        await update_state(self.db, "curation", step=name)
        started = time.monotonic()
        result = work()
        if inspect.isawaitable(result):
            result = await result
        self.record.durations[name] = round(time.monotonic() - started, 2)
        logger.info("step %s finished in %.1fs", name, self.record.durations[name])
        return result

    async def save(self) -> None:
        await self.db.audit_runs.replace_one(
            {"run_id": self.record.run_id}, self.record.model_dump(), upsert=True
        )

    async def finish(self, status: str, error: Exception | None = None) -> None:
        self.record.status = status
        self.record.error = repr(error) if error else None
        self.record.finished_at = datetime.now(UTC)
        await self.save()


async def curate(
    db: AsyncDatabase, raw: AsyncDatabase, now: datetime, imputer: Imputer
) -> tuple[str, CleanCatalog]:
    run = Run(db, now)
    run_id = run.record.run_id
    correlation_id_var.set(run_id)
    await update_state(
        db,
        "curation",
        status="running",
        rules_version=RULES_VERSION,
        run_id=run_id,
        step=None,
        progress=None,
        started_at=now,
        finished_at=None,
    )
    await run.save()
    try:
        raw_movies = await raw.movies.find().to_list()
        raw_reviews = await raw.reviews.find().to_list()
        audit = Audit(run_id, now)
        run.record.diagnosis = await run.step(
            "diagnosis", lambda: diagnose(raw_movies, raw_reviews, now)
        )
        movies = await run.step("movies", lambda: clean_movies(raw_movies, audit))
        reviews = await run.step("reviews", lambda: clean_reviews(raw_reviews, movies, audit))

        async def progress(done: int, total: int) -> None:
            await update_state(db, "curation", progress=Progress(done=done, total=total))
            # L01 tarda ~25 min: sin esto, quien mira `docker compose logs` no ve avance.
            if done == total or done % max(total // 10, 1) == 0:
                logger.info("imputation progress: %d/%d texts", done, total)

        reviews, run.record.imputation = await run.step(
            "imputation", lambda: imputer.run(reviews, audit, progress)
        )
        catalog = await run.step("validation", lambda: validate(movies, reviews, audit, now))

        await update_state(db, "curation", step="publication")
        started = time.monotonic()
        # Mientras la curación corre, el ingest-worker retiene los votos de la cola: nadie
        # escribe en el `reviews` que el rename va a reemplazar.
        user_reviews = await db.reviews.find({"source": "user"}).to_list()
        catalog = keep_user_reviews(catalog, user_reviews, audit)
        run.record.corrections = {rule: dict(counts) for rule, counts in audit.corrections.items()}
        run.record.postconditions = catalog.postconditions
        await publish_collections(
            db, {"movies": catalog.movies, "reviews": catalog.reviews, "audit_events": audit.events}
        )
        run.record.durations["publication"] = round(time.monotonic() - started, 2)
    except Exception as error:
        logger.exception("curation failed")
        await run.finish("failed", error)
        await update_state(db, "curation", status="failed", finished_at=run.record.finished_at)
        raise

    await run.finish("done")
    await update_state(db, "catalog", active="clean", version=run_id)
    await update_state(
        db,
        "curation",
        status="done",
        step=None,
        progress=None,
        finished_at=run.record.finished_at,
    )
    logger.info(
        "catalog published: %d movies, %d reviews, %d audit events",
        len(catalog.movies),
        len(catalog.reviews),
        len(audit.events),
    )
    return run_id, catalog


async def announce(channel, producer: str, run_id: str, catalog: CleanCatalog) -> None:
    """Va después de escribir `system_state`, que es la fuente de verdad (PLAN.md §4.1): si
    el curator muere antes de publicar, el recommender igual ve la curación terminada
    cuando lee el estado al arrancar."""
    envelope = Envelope[CatalogCleaned](
        message_id=uuid4(),
        type=CatalogCleaned.TYPE,
        occurred_at=datetime.now(UTC),
        producer=producer,
        correlation_id=run_id,
        payload=CatalogCleaned(
            run_id=run_id,
            catalog_version=run_id,
            counts={"movies": len(catalog.movies), "reviews": len(catalog.reviews)},
        ),
    )
    await publish(
        channel,
        EVENTS_EXCHANGE,
        CatalogCleaned.TYPE,
        envelope.model_dump_json().encode("utf-8"),
        correlation_id=run_id,
    )
