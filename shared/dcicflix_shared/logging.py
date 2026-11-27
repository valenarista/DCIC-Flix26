import json
import logging
import sys
from contextvars import ContextVar
from datetime import UTC, datetime

correlation_id_var: ContextVar[str | None] = ContextVar("correlation_id", default=None)


class JsonFormatter(logging.Formatter):
    def __init__(self, service: str) -> None:
        super().__init__()
        self._service = service

    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "service": self._service,
            "msg": record.getMessage(),
            "correlation_id": correlation_id_var.get(),
        }
        if record.exc_info:
            entry["exc"] = self.formatException(record.exc_info)
        return json.dumps(entry, ensure_ascii=False)


class _DropTransportErrors(logging.Filter):
    """aiormq loguea como ERROR cada intento de conexión fallido y después relanza la
    excepción: con el broker arrancando, el log se llenaba de errores que no lo son. El fallo
    ya lo reportan como advertencia `retry_with_backoff` o la reconexión de aio-pika."""

    def filter(self, record: logging.LogRecord) -> bool:
        return not str(record.msg).startswith("error when creating transport")


def setup_logging(service: str, level: str) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter(service))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)
    # Uvicorn configura sus propios handlers antes de importar la app: se los quita
    # para que todo salga por el formato JSON de arriba.
    for name in ("uvicorn", "uvicorn.error"):
        uvicorn_logger = logging.getLogger(name)
        uvicorn_logger.handlers.clear()
        uvicorn_logger.propagate = True
    # httpx loguea cada request como INFO: en un cold start eran ~940 de las ~950 líneas del
    # curator, una por inferencia, y tapaban el progreso. Los fallos los loguea quien llama.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    transport_logger = logging.getLogger("aiormq.connection")
    if not any(isinstance(f, _DropTransportErrors) for f in transport_logger.filters):
        transport_logger.addFilter(_DropTransportErrors())
