"""Segunda capa del bloqueo por fase (PLAN.md §4.3): la UI deshabilita, la API rechaza."""

from collections.abc import Awaitable, Callable
from typing import Literal

from fastapi import Request
from pymongo.errors import PyMongoError

from app.errors import ApiError
from app.status import build_status
from dcicflix_shared.state import read_state

RETRY_AFTER_SECONDS = "10"

Feature = Literal["recommendations", "interactions", "translation", "chat"]


def require_feature(feature: Feature, message: str) -> Callable[[Request], Awaitable[None]]:
    """Dependencia de FastAPI: 503 `CATALOG_NOT_READY` mientras el flag esté apagado."""

    async def dependency(request: Request) -> None:
        try:
            state = await read_state(request.app.state.db)
        except PyMongoError as exc:
            raise ApiError(
                503,
                "STATE_UNAVAILABLE",
                "No se pudo leer el estado del sistema",
                headers={"Retry-After": RETRY_AFTER_SECONDS},
            ) from exc
        hub = getattr(request.app.state, "status_hub", None)
        # Durante la gracia inicial del warm start el hub informa INDEXING mientras el
        # recomendador abre el puerto: la API bloquea con el mismo criterio.
        recommender_alive = None if hub is not None and hub.starting_up() else True
        if not getattr(build_status(state, recommender_alive=recommender_alive).features, feature):
            raise ApiError(
                503,
                "CATALOG_NOT_READY",
                message,
                headers={"Retry-After": RETRY_AFTER_SECONDS},
            )

    return dependency
