"""Operaciones del worker sobre `dcicflix` (PLAN.md §5.3)."""

from datetime import UTC, datetime
from enum import StrEnum
from typing import Literal

from bson import ObjectId
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError

from dcicflix_shared.contracts.messages import InteractionSubmit


class UpsertOutcome(StrEnum):
    CREATED = "created"
    UPDATED = "updated"
    # Misma interacción ya guardada: el mensaje se reentregó tras un corte.
    REDELIVERED = "redelivered"
    # Ya hay un voto más nuevo del usuario: este mensaje no cambia nada.
    SUPERSEDED = "superseded"


async def find_user_name(db: AsyncDatabase, user_id: str) -> str | None:
    """`Review` exige `user_name` y el mensaje no lo trae: se toma de una reseña previa
    del usuario. Sin ninguna, el usuario no existe en el catálogo."""
    review = await db.reviews.find_one(
        {"user_id": user_id, "user_name": {"$type": "string"}}, {"user_name": 1}
    )
    return review["user_name"] if review else None


async def movie_exists(db: AsyncDatabase, movie_id: str) -> bool:
    return await db.movies.find_one({"_id": movie_id}, {"_id": 1}) is not None


async def upsert_review(
    db: AsyncDatabase, submit: InteractionSubmit, occurred_at: datetime, user_name: str
) -> UpsertOutcome:
    """Idempotente por (user_id, movie_id) y sin pisar un voto más nuevo.

    Dos pasos en lugar de un upsert: el id de la reseña debe ser un string hexadecimal
    (contrato de `Review`) y un upsert generaría un ObjectId. El `$lt` y el índice único
    hacen que cada paso sea atómico aunque dos mensajes del mismo par compitan."""
    key = {"user_id": submit.user_id, "movie_id": submit.movie_id}
    fields = {
        "rating": submit.rating,
        "rating_source": "user",
        "text": submit.text,
        "date": occurred_at,
        "source": "user",
        "interaction_id": str(submit.interaction_id),
    }
    # Una reseña semilla con fecha futura (R07) no debe impedir que el usuario actualice su voto.
    overwrite_filter = {**key, "$or": [{"date": {"$lt": occurred_at}}, {"source": "seed"}]}
    result = await db.reviews.update_one(overwrite_filter, {"$set": fields})
    if result.matched_count:
        return UpsertOutcome.UPDATED
    try:
        await db.reviews.insert_one(
            {"_id": str(ObjectId()), **key, "user_name": user_name, **fields}
        )
    except DuplicateKeyError:
        # Con prefetch > 1 dos votos nuevos del mismo par pueden pasar ambos el primer update_one
        # y chocar acá: si este mensaje es más nuevo que el recién insertado, lo reemplaza.
        retry = await db.reviews.update_one(overwrite_filter, {"$set": fields})
        if retry.matched_count:
            return UpsertOutcome.UPDATED
        existing = await db.reviews.find_one(key, {"interaction_id": 1})
        if existing and existing.get("interaction_id") == fields["interaction_id"]:
            return UpsertOutcome.REDELIVERED
        return UpsertOutcome.SUPERSEDED
    return UpsertOutcome.CREATED


async def record_result(
    db: AsyncDatabase,
    submit: InteractionSubmit,
    status: Literal["persisted", "rejected"],
    reason: str | None = None,
) -> None:
    """De acá lee el gateway `GET /api/interactions/{id}`: sin documento, está pendiente."""
    await db.interaction_log.replace_one(
        {"_id": str(submit.interaction_id)},
        {
            "status": status,
            "reason": reason,
            "user_id": submit.user_id,
            "movie_id": submit.movie_id,
            "processed_at": datetime.now(UTC),
        },
        upsert=True,
    )
