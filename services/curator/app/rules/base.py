"""Piezas comunes de las reglas de PLAN.md §6.2.

Cada regla vive en su módulo con su detector y su tratamiento, y el diagnóstico usa ese
mismo detector: así "detectadas" y "saneadas" en `/audit` se pueden comparar (§6.1, paso 9).
Las reglas trabajan sobre documentos con la forma del crudo (ObjectId y datetime nativos,
`comment` en lugar de `text`); la conversión al contrato limpio es un paso posterior."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

Document = Mapping[str, Any]
Action = Literal["updated", "deleted", "merged", "remapped", "flagged"]


@dataclass(frozen=True)
class Fix:
    """Resultado de un tratamiento. `changes` son los campos de primer nivel que cambian;
    `flagged` es detectado y no corregido del todo, con el motivo en `evidence`."""

    action: Action
    changes: Mapping[str, Any] = field(default_factory=dict)
    evidence: Mapping[str, Any] | None = None


def is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def is_number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)
