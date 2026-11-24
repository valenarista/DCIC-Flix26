import re
from datetime import UTC, datetime, timedelta

from app.rules.base import Document, Fix, is_int

_ISO = re.compile(r"\d{4}-\d{2}-\d{2}")
_DAY_MONTH = re.compile(r"(\d{2})/(\d{2})/(\d{4})")
_CIRCA = re.compile(r"circa (\d{4})")


def detect(review: Document) -> bool:
    return not isinstance(review.get("date"), datetime)


def _day_month(match: re.Match) -> Fix:
    day, month, year = (int(part) for part in match.groups())
    date = datetime(year, month, day, tzinfo=UTC)
    # dd/mm es el formato del crudo: 105 fechas solo encajan así y ninguna como mm/dd. Las
    # que encajan de las dos formas se interpretan igual, pero quedan marcadas.
    if day <= 12 and month <= 12 and day != month:
        return Fix("flagged", {"date": date}, {"reason": "ambiguous", "format": "dd/mm/yyyy"})
    return Fix("updated", {"date": date}, {"format": "dd/mm/yyyy"})


def fix(review: Document) -> Fix:
    value = review["date"]
    text = value.strip() if isinstance(value, str) else ""
    try:
        if is_int(value):
            date = datetime.fromtimestamp(value / 1000, UTC)
            return Fix("updated", {"date": date}, {"format": "epoch_ms"})
        if _ISO.fullmatch(text):
            date = datetime.fromisoformat(text).replace(tzinfo=UTC)
            return Fix("updated", {"date": date}, {"format": "iso"})
        if match := _DAY_MONTH.fullmatch(text):
            return _day_month(match)
    except ValueError:
        return Fix("flagged", evidence={"reason": "unparseable"})
    if text.casefold() == "yesterday":
        # El _id dice cuándo generó la cátedra el documento: "ayer" es relativo a eso.
        date = review["_id"].generation_time - timedelta(days=1)
        return Fix("updated", {"date": date}, {"format": "yesterday"})
    if match := _CIRCA.fullmatch(text):
        # D12: mitad del año, la fecha que menos se aleja de cualquier día de ese año.
        date = datetime(int(match.group(1)), 7, 1, tzinfo=UTC)
        return Fix("updated", {"date": date}, {"format": "circa", "precision": "year"})
    return Fix("flagged", evidence={"reason": "unparseable"})
