"""Filtro de citas durante el streaming y extracción validada de películas citadas.

El prompt pide cerrar con `CITED: 1, 3` (o `CITED: none`) para identificar las películas del
contexto sin hacer una segunda inferencia. Esta capa oculta esa línea del texto visible y
respalda con coincidencia exacta de títulos si el modelo de 3B la omite."""

import re
from collections.abc import Sequence

from app.chat.schemas import CandidateMovie

# Margen suficiente para retener `\n\nCITED:` aunque llegue repartido en tokens cortos.
TAIL_HOLD = 20

# En mayúsculas admite separador de espacio o salto de línea; en minúsculas exige salto
# de línea previo para no truncar palabras en inglés como "excited:" o "as cited:".
_CITED_START_RE = re.compile(r"(?:(?:\r?\n)+\s*(?i:cited)|(?:\r?\n|\s)*(?<!\w)CITED)\s*:")
_CITED_VALUE_RE = re.compile(r"(?:(?:\r?\n)+\s*(?i:cited)|(?:^|\r?\n|\s)CITED)\s*:\s*([^\r\n]*)")
_NONE_VALUES = {"none", "ninguna", "ninguno", "-", "n/a", ""}


class CitationStreamFilter:
    """Retiene una cola corta de caracteres para suprimir la línea final `CITED: ...`."""

    def __init__(self) -> None:
        self._pending = ""
        self._suppressing = False
        self._chunks: list[str] = []

    @property
    def full_text(self) -> str:
        return "".join(self._chunks)

    def feed(self, chunk: str) -> str:
        self._chunks.append(chunk)
        if self._suppressing:
            return ""
        self._pending += chunk
        if match := _CITED_START_RE.search(self._pending):
            self._suppressing = True
            visible = self._pending[: match.start()].rstrip()
            self._pending = ""
            return visible
        if len(self._pending) <= TAIL_HOLD:
            return ""
        emit = self._pending[:-TAIL_HOLD]
        self._pending = self._pending[-TAIL_HOLD:]
        return emit

    def finish(self) -> str:
        if self._suppressing or not self._pending:
            self._pending = ""
            return ""
        if match := _CITED_START_RE.search(self._pending):
            visible = self._pending[: match.start()].rstrip()
        else:
            visible = self._pending
        self._pending = ""
        return visible


def _match_titles(text: str, candidates: Sequence[CandidateMovie]) -> list[CandidateMovie]:
    """Respaldo determinista: detecta títulos del contexto nombrados en el texto visible."""
    if not text or not candidates:
        return []
    found: list[tuple[int, CandidateMovie]] = []
    taken_spans: list[tuple[int, int]] = []

    # Más largos primero para que "The Matrix Reloaded" no ceda ante "The Matrix".
    ordered = sorted(candidates, key=lambda movie: len(movie.title), reverse=True)
    for movie in ordered:
        title = movie.title.strip()
        if not title:
            continue
        # Títulos de <= 3 letras ("Up", "Her", "It") exigen respetar mayúsculas o ir con año
        # para evitar falsos positivos contra palabras comunes.
        flags = 0 if len(title) <= 3 else re.IGNORECASE
        pattern = re.compile(rf"(?<!\w){re.escape(title)}(?!\w)", flags)
        for match in pattern.finditer(text):
            start, end = match.span()
            if any(start < prev_end and end > prev_start for prev_start, prev_end in taken_spans):
                continue
            taken_spans.append((start, end))
            found.append((start, movie))
            break

    found.sort(key=lambda item: item[0])
    return [movie for _, movie in found]


def extract_cited_movies(
    full_text: str, candidates: Sequence[CandidateMovie]
) -> list[CandidateMovie]:
    """Devuelve solo películas presentes en `candidates`, en orden y sin duplicados."""
    if not candidates:
        return []

    matches = list(_CITED_VALUE_RE.finditer(full_text))
    visible_prose = full_text
    if matches:
        last = matches[-1]
        visible_prose = full_text[: last.start()]
        raw_value = last.group(1).strip()
        if raw_value.lower().split()[0:1] == ["none"] or raw_value.lower() in _NONE_VALUES:
            return []
        cited: list[CandidateMovie] = []
        seen: set[str] = set()
        for token in re.findall(r"\d+", raw_value):
            index = int(token)
            if 1 <= index <= len(candidates):
                movie = candidates[index - 1]
                if movie.id not in seen:
                    seen.add(movie.id)
                    cited.append(movie)
        if cited:
            return cited

    return _match_titles(visible_prose, candidates)
