from fastapi import APIRouter, Request
from pymongo.errors import PyMongoError

from app.errors import ApiError
from app.status import StatusResponse, build_status
from dcicflix_shared.state import read_state

router = APIRouter(prefix="/api", tags=["status"])


@router.get("/status")
async def get_status(request: Request) -> StatusResponse:
    try:
        state = await read_state(request.app.state.db)
    except PyMongoError as exc:
        raise ApiError(503, "STATE_UNAVAILABLE", "No se pudo leer el estado del sistema") from exc
    return build_status(state)
