import re

from app.rules.base import Document, Fix

# El enunciado define el universo de usuarios: usr_0001 a usr_2000. El crudo trae además
# "Anonymous" con user_id vacío y con usr_0000: no hay a quién atribuirles el voto.
_USER_ID = re.compile(r"usr_(\d{4})")
USERS = range(1, 2001)


def is_known_user(user_id: object) -> bool:
    match = _USER_ID.fullmatch(user_id) if isinstance(user_id, str) else None
    return match is not None and int(match.group(1)) in USERS


def detect(review: Document) -> bool:
    return not is_known_user(review.get("user_id"))


def fix(review: Document) -> Fix:
    return Fix("deleted")
