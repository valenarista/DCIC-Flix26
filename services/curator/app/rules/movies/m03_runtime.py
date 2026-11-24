import re

from app.rules.base import Document, Fix, is_int

_MINUTES = re.compile(r"(\d+)(?:\s*min)?")
_HOURS_MINUTES = re.compile(r"(\d+)h\s*(\d+)m")


def parse_runtime(value: object) -> int | None:
    """Minutos de `95`, `"95"`, `"120 min"` o `"1h 30m"`. Un negativo se toma en valor
    absoluto: en el crudo son duraciones normales con el signo cambiado."""
    text = value.strip() if isinstance(value, str) else ""
    if is_int(value):
        minutes = abs(value)
    elif match := _MINUTES.fullmatch(text):
        minutes = int(match.group(1))
    elif match := _HOURS_MINUTES.fullmatch(text):
        minutes = int(match.group(1)) * 60 + int(match.group(2))
    else:
        return None
    return minutes or None


def detect(movie: Document) -> bool:
    runtime = movie.get("runtime")
    # Más de 600 minutos no es anomalía: hay miniseries como Band of Brothers.
    return runtime is not None and not (is_int(runtime) and runtime > 0)


def fix(movie: Document) -> Fix:
    return Fix("updated", {"runtime": parse_runtime(movie["runtime"])})
