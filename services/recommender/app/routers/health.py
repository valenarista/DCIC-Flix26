from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pymongo.errors import PyMongoError

router = APIRouter(include_in_schema=False)


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/ready")
async def ready(request: Request) -> JSONResponse:
    db = getattr(request.app.state, "db", None)
    if db is None:
        mongo_ok = False
    else:
        try:
            await db.command("ping")
            mongo_ok = True
        except PyMongoError:
            mongo_ok = False
    broker = getattr(request.app.state, "broker", None)
    rabbitmq_ok = bool(broker and broker.connected.is_set())
    model_ok = getattr(request.app.state, "model", None) is not None
    checks = {"mongo": mongo_ok, "rabbitmq": rabbitmq_ok, "model": model_ok}
    all_ok = all(checks.values())
    return JSONResponse(
        status_code=200 if all_ok else 503,
        content={"status": "ready" if all_ok else "not_ready", "checks": checks},
    )
