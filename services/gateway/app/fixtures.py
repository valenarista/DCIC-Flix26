"""Respuestas de ejemplo de los endpoints de PLAN.md §5.1 que todavía no tienen
implementación. Cada hito reemplaza el uso de estas constantes por la lógica real; cuando
no quede ninguna referencia, este módulo se elimina."""

from datetime import UTC, datetime

from app.schemas import (
    AuditSummary,
    LlmCalibration,
    Page,
    RuleCount,
    TranslateItem,
    TranslateResponse,
)
from dcicflix_shared.contracts.documents import AuditEvent

NOW = datetime(2026, 11, 20, 18, 7, 31, tzinfo=UTC)
MOVIE_ID = "573a1390f29313caabcd4135"

AUDIT_EVENT = AuditEvent(
    run_id="cur-20261120-1800",
    rule="L01",
    entity="review",
    entity_id="5a9427648b0beebeb69579e7",
    action="imputed",
    before={"rating": None, "text": "An absolute masterpiece of tension."},
    after={"rating": 5, "rating_source": "llm"},
    evidence={"model": "qwen2.5:3b", "confidence": 0.86},
    ts=NOW,
)

AUDIT_EVENTS_PAGE = Page[AuditEvent](items=[AUDIT_EVENT], page=1, size=20, total=1)

AUDIT_SUMMARY = AuditSummary(
    run_id="cur-20261120-1800",
    rules_version=1,
    llm_model="qwen2.5:3b",
    duration_seconds=412.5,
    rules=[
        RuleCount(rule="M01", description="Espacios espurios en el título", detected=120, fixed=120)
    ],
    postconditions={"orphan_reviews": 0, "duplicate_votes": 0},
    llm=LlmCalibration(
        imputed=480,
        stars_distribution={"1": 40, "2": 60, "3": 120, "4": 150, "5": 110},
        exact_accuracy=0.62,
        within_one_accuracy=0.93,
        mae=0.48,
        confusion_matrix=[[8, 2, 0, 0, 0]] * 5,
    ),
)

TRANSLATION = TranslateResponse(
    target_lang="es",
    items=[TranslateItem(key="plot", text="Un grupo de bandidos asalta un tren.")],
)

CHAT_STREAM = [
    'event: token\ndata: {"text": "Te recomiendo "}\n\n',
    'event: token\ndata: {"text": "The Great Train Robbery."}\n\n',
    f'event: done\ndata: {{"movie_ids": ["{MOVIE_ID}"]}}\n\n',
]
