from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request
from pymongo import ASCENDING

from app.errors import ApiError
from app.schemas import Page
from dcicflix_shared.contracts.documents import AuditAction, AuditEvent, AuditRun
from dcicflix_shared.state import read_state

router = APIRouter(prefix="/api/audit", tags=["audit"])


async def published_run_id(request: Request) -> str:
    """La auditoría que se muestra es la del catálogo publicado: `audit_events` se reemplaza
    junto con él, así que una corrida en curso todavía no tiene eventos que leer."""
    version = (await read_state(request.app.state.db)).catalog.version
    if version is None:
        raise ApiError(
            404, "AUDIT_NOT_READY", "La primera curación todavía no terminó de publicarse"
        )
    return version


RunId = Annotated[str, Depends(published_run_id)]


@router.get("/summary")
async def audit_summary(request: Request, run_id: RunId) -> AuditRun:
    document = await request.app.state.db.audit_runs.find_one({"run_id": run_id})
    if document is None:
        raise ApiError(404, "AUDIT_NOT_READY", "No se encontró la corrida del catálogo publicado")
    return AuditRun.model_validate(document)


@router.get("/events")
async def audit_events(
    request: Request,
    run_id: RunId,
    rule: Annotated[str | None, Query(pattern=r"^([MRL]\d{2}|UNCLASSIFIED)$")] = None,
    entity: Literal["movie", "review"] | None = None,
    action: AuditAction | None = None,
    q: Annotated[str | None, Query(pattern=r"^[0-9a-f]{1,24}$")] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> Page[AuditEvent]:
    """`q` es un prefijo del id de la película o la reseña: el patrón solo deja pasar hex,
    así que el regex anclado no necesita escape y usa el índice de `entity_id`."""
    query: dict = {"run_id": run_id}
    if rule:
        query["rule"] = rule
    if entity:
        query["entity"] = entity
    if action:
        query["action"] = action
    if q:
        query["entity_id"] = {"$regex": f"^{q}"}
    events = request.app.state.db.audit_events
    cursor = events.find(query, {"_id": 0}).sort("_id", ASCENDING).skip((page - 1) * size)
    items = await cursor.limit(size).to_list()
    return Page[AuditEvent](
        items=[AuditEvent.model_validate(item) for item in items],
        page=page,
        size=size,
        total=await events.count_documents(query),
    )
