from app.rules.base import Document, Fix
from dcicflix_shared.normalize import is_int, parse_runtime


def detect(movie: Document) -> bool:
    runtime = movie.get("runtime")
    # Más de 600 minutos no es anomalía: hay miniseries como Band of Brothers.
    return runtime is not None and not (is_int(runtime) and runtime > 0)


def fix(movie: Document) -> Fix:
    return Fix("updated", {"runtime": parse_runtime(movie["runtime"])})
