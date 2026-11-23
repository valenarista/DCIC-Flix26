"""Respuestas de ejemplo de los endpoints de PLAN.md §5.1 que todavía no tienen
implementación. Cada hito reemplaza el uso de estas constantes por la lógica real; cuando
no quede ninguna referencia, este módulo se elimina."""

from datetime import UTC, datetime

from app.schemas import (
    AuditSummary,
    InteractionAccepted,
    InteractionStatus,
    LlmCalibration,
    MovieSummary,
    Page,
    Recommendation,
    RuleCount,
    TranslateItem,
    TranslateResponse,
    UserSummary,
)
from dcicflix_shared.contracts.documents import AuditEvent, Imdb, Movie, Review

NOW = datetime(2026, 11, 20, 18, 7, 31, tzinfo=UTC)
MOVIE_ID = "573a1390f29313caabcd4135"
INTERACTION_ID = "6f1c2a9e-0d1b-4c1f-9a77-3b2b5d8e9f10"

MOVIE_SUMMARY = MovieSummary(
    id=MOVIE_ID,
    title="The Great Train Robbery",
    year=1903,
    genres=["Short", "Western"],
    poster=None,
    imdb_rating=7.4,
)

MOVIE = Movie(
    id=MOVIE_ID,
    title="The Great Train Robbery",
    year=1903,
    runtime=11,
    genres=["Short", "Western"],
    directors=["Edwin S. Porter"],
    cast=["A.C. Abadie", "Gilbert M. Anderson"],
    plot="A group of bandits stage a brazen train hold-up.",
    fullplot="Among the earliest existing films in American cinema.",
    released=datetime(1903, 12, 1, tzinfo=UTC),
    imdb=Imdb(rating=7.4, votes=9847, id=439),
)

REVIEW = Review(
    id="5a9427648b0beebeb69579e7",
    user_id="usr_0042",
    user_name="Leo Roberts",
    movie_id=MOVIE_ID,
    rating=4,
    rating_source="original",
    text="A landmark of early cinema.",
    date=datetime(2012, 3, 26, 23, 20, 16, tzinfo=UTC),
    source="seed",
)

AUDIT_EVENT = AuditEvent(
    run_id="cur-20261120-1800",
    rule="L01",
    entity="review",
    entity_id=REVIEW.id,
    action="imputed",
    before={"rating": None, "text": "An absolute masterpiece of tension."},
    after={"rating": 5, "rating_source": "llm"},
    evidence={"model": "qwen2.5:3b", "confidence": 0.86},
    ts=NOW,
)

GENRES = ["Action", "Comedy", "Drama", "Short", "Western"]

MOVIES_PAGE = Page[MovieSummary](items=[MOVIE_SUMMARY], page=1, size=20, total=1)
REVIEWS_PAGE = Page[Review](items=[REVIEW], page=1, size=20, total=1)
AUDIT_EVENTS_PAGE = Page[AuditEvent](items=[AUDIT_EVENT], page=1, size=20, total=1)
USERS = [UserSummary(user_id="usr_0042", user_name="Leo Roberts", review_count=31)]

INTERACTION_ACCEPTED = InteractionAccepted(interaction_id=INTERACTION_ID)
INTERACTION_STATUS = InteractionStatus(interaction_id=INTERACTION_ID, status="persisted")

RECOMMENDATIONS = [
    Recommendation(movie=MOVIE_SUMMARY, score=0.91, explanation="Porque valoraste alto Heat")
]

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

STATUS_STREAM = [
    'event: status\ndata: {"phase": "CURATING", "message": "Curando el catálogo"}\n\n',
]

CHAT_STREAM = [
    'event: token\ndata: {"text": "Te recomiendo "}\n\n',
    'event: token\ndata: {"text": "The Great Train Robbery."}\n\n',
    f'event: done\ndata: {{"movie_ids": ["{MOVIE_ID}"]}}\n\n',
]
