from typing import Annotated, Literal

from fastapi import APIRouter, Query

from app import fixtures
from app.schemas import AuditSummary, Page
from dcicflix_shared.contracts.documents import AuditEvent

router = APIRouter(prefix="/api/audit", tags=["audit"])


@router.get("/summary")
async def audit_summary() -> AuditSummary:
    return fixtures.AUDIT_SUMMARY


@router.get("/events")
async def audit_events(
    rule: str | None = None,
    entity: Literal["movie", "review"] | None = None,
    q: str | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
) -> Page[AuditEvent]:
    return fixtures.AUDIT_EVENTS_PAGE
