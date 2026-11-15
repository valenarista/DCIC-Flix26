from fastapi import APIRouter

from app import fixtures
from app.schemas import InteractionAccepted, InteractionRequest, InteractionStatus

router = APIRouter(prefix="/api/interactions", tags=["interactions"])


@router.post("", status_code=202)
async def submit_interaction(body: InteractionRequest) -> InteractionAccepted:
    return fixtures.INTERACTION_ACCEPTED


@router.get("/{interaction_id}")
async def get_interaction(interaction_id: str) -> InteractionStatus:
    return fixtures.INTERACTION_STATUS
