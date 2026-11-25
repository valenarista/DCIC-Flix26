from datetime import datetime, timedelta

from app.rules.base import Document, Fix
from dcicflix_shared.normalize import parse_date


def detect(review: Document) -> bool:
    return not isinstance(review.get("date"), datetime)


def fix(review: Document) -> Fix:
    value = review["date"]
    if parsed := parse_date(value):
        evidence = {"format": parsed.format}
        if parsed.format == "circa":
            evidence["precision"] = "year"
        # Las que encajan como dd/mm y como mm/dd se interpretan dd/mm, pero quedan marcadas.
        if parsed.ambiguous:
            return Fix("flagged", {"date": parsed.value}, {"reason": "ambiguous", **evidence})
        return Fix("updated", {"date": parsed.value}, evidence)
    if isinstance(value, str) and value.strip().casefold() == "yesterday":
        # El _id dice cuándo generó la cátedra el documento: "ayer" es relativo a eso.
        date = review["_id"].generation_time - timedelta(days=1)
        return Fix("updated", {"date": date}, {"format": "yesterday"})
    return Fix("flagged", evidence={"reason": "unparseable"})
