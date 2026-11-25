"""Comentarios basura (R04). Corre después de R06 para saber si el rating es válido, y antes
de R05 para que la resolución de duplicados prefiera el voto con texto (PLAN.md §6.1)."""

from app.rules.base import Document, Fix
from dcicflix_shared.normalize import is_valid_rating

# Valores de relleno del dataset. Textos cortos con opinión ("ok", "good") no entran:
# decidir si son spam es tarea del juez L02, no de una lista.
JUNK_COMMENTS = frozenset(
    {
        "...",
        "???",
        "1234",
        "asdf",
        "asdfghjkl",
        "idk",
        "movie",
        "n/a",
        "no comment",
        "none",
        "test",
    }
)


def is_junk_comment(text: object) -> bool:
    """None no es basura: es como queda un voto al que se le sacó el comentario (D4)."""
    if text is None:
        return False
    if not isinstance(text, str):
        return True
    folded = text.strip().casefold()
    return (
        folded in JUNK_COMMENTS
        or not any(char.isalnum() for char in folded)
        or len(set(folded)) == 1
    )


def detect(review: Document) -> bool:
    return is_junk_comment(review.get("comment"))


def fix(review: Document) -> Fix:
    if is_valid_rating(review.get("rating")):
        return Fix("updated", {"comment": None})
    return Fix("deleted", evidence={"reason": "no_rating"})
