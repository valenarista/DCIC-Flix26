"""Paso 10 de PLAN.md §6.1: escribe el catálogo limpio en colecciones `*_staging`, crea los
índices y recién al final las renombra. Un fallo antes del rename deja el catálogo anterior
intacto, y el reintento empieza borrando el staging que haya quedado (§6.5)."""

from collections.abc import Sequence
from itertools import batched

from pymongo import ASCENDING, DESCENDING, TEXT, IndexModel
from pymongo.asynchronous.database import AsyncDatabase

BATCH_SIZE = 1000
STAGING_SUFFIX = "_staging"

INDEXES: dict[str, list[IndexModel]] = {
    "movies": [
        IndexModel([("title", TEXT)]),
        IndexModel([("genres", ASCENDING)]),
        IndexModel([("year", ASCENDING)]),
        IndexModel([("imdb.rating", DESCENDING)]),
    ],
    "reviews": [
        IndexModel([("user_id", ASCENDING), ("movie_id", ASCENDING)], unique=True),
        IndexModel([("movie_id", ASCENDING), ("date", DESCENDING)]),
        IndexModel([("user_id", ASCENDING)]),
    ],
    "audit_events": [
        IndexModel([("run_id", ASCENDING), ("rule", ASCENDING)]),
        IndexModel([("entity_id", ASCENDING)]),
    ],
}


async def publish_collections(db: AsyncDatabase, collections: dict[str, Sequence[dict]]) -> None:
    """`audit_events` también pasa por staging: así siempre describe la corrida vigente y
    no quedan eventos sueltos de una corrida que falló."""
    for name, documents in collections.items():
        staging = db[name + STAGING_SUFFIX]
        await staging.drop()
        for batch in batched(documents, BATCH_SIZE):
            await staging.insert_many(batch, ordered=False)
        await staging.create_indexes(INDEXES[name])
    for name in collections:
        await db[name + STAGING_SUFFIX].rename(name, dropTarget=True)
