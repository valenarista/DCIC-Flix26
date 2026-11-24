"""`released` ya es Date en todo el crudo: la regla solo detecta y no tiene tratamiento
(PLAN.md §6.2). Si alguna vez cuenta algo, se ve en el diagnóstico y en la validación final."""

from datetime import datetime

from app.rules.base import Document


def detect(movie: Document) -> bool:
    released = movie.get("released")
    return released is not None and not isinstance(released, datetime)
