"""Interpretación de los valores sucios del crudo (PLAN.md §6.2).

Las usan el curator, para sanear el catálogo, y el gateway, para mostrar el crudo mientras
se cura: con una sola versión, la película se ve igual antes y después de la curación."""

import re
import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime

from dcicflix_shared.contracts.documents import YEAR_MAX, YEAR_MIN

# El primer grupo de 4 dígitos: "2010è", "circa 2013" y rangos de miniseries "2006è2012".
_YEAR = re.compile(r"\d{4}")
_MINUTES = re.compile(r"(\d+)(?:\s*min)?")
_HOURS_MINUTES = re.compile(r"(\d+)h\s*(\d+)m")
_GENRE_SEPARATORS = re.compile(r"[,/|]")
_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_DAY_MONTH_DATE = re.compile(r"(\d{2})/(\d{2})/(\d{4})")
_CIRCA_DATE = re.compile(r"circa (\d{4})")


def is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def is_number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def normalize_title(title: str) -> str:
    return " ".join(unicodedata.normalize("NFC", title).split())


def normalize_rated(rated: str) -> str:
    return rated.strip().upper()


def parse_year(value: object) -> int | None:
    if is_int(value):
        year = abs(value)
    elif isinstance(value, str) and (match := _YEAR.search(value)):
        year = int(match.group())
    else:
        return None
    return year if YEAR_MIN <= year <= YEAR_MAX else None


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


def split_genres(value: object) -> list[str]:
    """El vocabulario del crudo ya es canónico: alcanza con separar y recortar."""
    parts = _GENRE_SEPARATORS.split(value) if isinstance(value, str) else value
    if not isinstance(parts, list):
        return []
    return [genre.strip() for genre in parts if isinstance(genre, str) and genre.strip()]


def parse_imdb_rating(value: object) -> float | None:
    if isinstance(value, str):
        try:
            value = float(value.replace(",", "."))
        except ValueError:
            return None
    if not is_number(value):
        return None
    if 0 <= value <= 10:
        return float(value)
    # IMDb usa un decimal, así que un rating llevado a 0–100 da un entero (62.0 es 6.2).
    # Los 14.5 del crudo no son de esa escala: sus copias duplicadas tienen 5.2, 6.1 o 6.4.
    if 10 < value <= 100 and value == int(value):
        return value / 10
    return None


def parse_votes(value: object) -> int | None:
    if is_int(value):
        return value if value >= 0 else None
    digits = value.replace(",", "").strip() if isinstance(value, str) else ""
    return int(digits) if digits.isdigit() else None


def is_valid_rating(rating: object) -> bool:
    return is_int(rating) and 1 <= rating <= 5


def parse_rating(value: object) -> int | None:
    """Fuera de 1–5 (0, 6, 10, 100, 999, -1) no hay escala que lo explique: queda None y,
    si la reseña tiene texto, lo infiere L01."""
    if isinstance(value, str):
        try:
            value = int(value.strip())
        except ValueError:
            return None
    return value if is_valid_rating(value) else None


@dataclass(frozen=True)
class ParsedDate:
    value: datetime
    format: str
    # Encaja como dd/mm y como mm/dd: se interpreta dd/mm igual, pero queda marcada.
    ambiguous: bool = False


def parse_date(value: object) -> ParsedDate | None:
    """Fechas del crudo que se interpretan sin mirar el resto del documento: epoch en
    milisegundos, ISO, dd/mm/yyyy y "circa yyyy". "yesterday" depende del `_id` y la
    resuelve la regla R01."""
    text = value.strip() if isinstance(value, str) else ""
    try:
        if is_int(value):
            return ParsedDate(datetime.fromtimestamp(value / 1000, UTC), "epoch_ms")
        if _ISO_DATE.fullmatch(text):
            return ParsedDate(datetime.fromisoformat(text).replace(tzinfo=UTC), "iso")
        if match := _DAY_MONTH_DATE.fullmatch(text):
            day, month, year = (int(part) for part in match.groups())
            # dd/mm es el formato del crudo: 105 fechas solo encajan así y ninguna como mm/dd.
            ambiguous = day <= 12 and month <= 12 and day != month
            return ParsedDate(datetime(year, month, day, tzinfo=UTC), "dd/mm/yyyy", ambiguous)
        if match := _CIRCA_DATE.fullmatch(text):
            # D12: mitad del año, la fecha que menos se aleja de cualquier día de ese año.
            return ParsedDate(datetime(int(match.group(1)), 7, 1, tzinfo=UTC), "circa")
    except (ValueError, OverflowError, OSError):
        return None
    return None
