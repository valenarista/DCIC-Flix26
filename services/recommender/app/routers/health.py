from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pymongo.errors import PyMongoError

router = APIRouter(include_in_schema=False)


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/ready")
async def ready(request: Request) -> JSONResponse:
    try:
        await request.app.state.db.command("ping")
        mongo_ok = True
    except PyMongoError:
        mongo_ok = False
    rabbitmq_ok = request.app.state.broker.connected.is_set()
    checks = {"mongo": mongo_ok, "rabbitmq": rabbitmq_ok}
    all_ok = all(checks.values())
    return JSONResponse(
        status_code=200 if all_ok else 503,
        content={"status": "ready" if all_ok else "not_ready", "checks": checks},
    )
