from datetime import datetime

from app.rules.base import Document, Fix
from dcicflix_shared.contracts.documents import YEAR_MAX, YEAR_MIN
from dcicflix_shared.normalize import is_int, parse_year


def _valid(year: object) -> bool:
    return is_int(year) and YEAR_MIN <= year <= YEAR_MAX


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
