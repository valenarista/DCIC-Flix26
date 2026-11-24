import re
from datetime import datetime

from app.rules.base import Document, Fix, is_int
from dcicflix_shared.contracts.documents import YEAR_MAX, YEAR_MIN

# El primer grupo de 4 dígitos: "2010è", "circa 2013" y rangos de miniseries "2006è2012".
_YEAR = re.compile(r"\d{4}")


def _valid(year: object) -> bool:
    return is_int(year) and YEAR_MIN <= year <= YEAR_MAX


def parse_year(value: object) -> int | None:
    if is_int(value):
        year = abs(value)
    elif isinstance(value, str) and (match := _YEAR.search(value)):
        year = int(match.group())
    else:
        return None
    return year if _valid(year) else None


def detect(movie: Document) -> bool:
    year = movie.get("year")
    released = movie.get("released")
    # Un año null también es anomalía: sample_mflix trae año en todas las películas. Si el
    # estreno es anterior al año, vale el más antiguo (decisión del equipo, PLAN.md §6.2).
    return not _valid(year) or (isinstance(released, datetime) and released.year < year)


def fix(movie: Document) -> Fix:
    released = movie.get("released")
    candidates = [parse_year(movie.get("year"))]
    if isinstance(released, datetime):
        candidates.append(parse_year(released.year))
    years = [year for year in candidates if year is not None]
    if not years:
        return Fix("flagged", {"year": None}, {"reason": "no_valid_year"})
    return Fix("updated", {"year": min(years)})
