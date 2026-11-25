"""Pipeline de curación (PLAN.md §6.1, pasos 1 a 9) sobre documentos en memoria.

No toca Mongo: recibe el crudo tal como lo devuelve pymongo y deja listos los documentos
limpios, los `audit_events` y el resumen de la corrida. La publicación (staging, rename,
`system_state` y evento) está en `app.publication`. L01 llega en M2: hasta entonces las
reseñas sin rating sobreviven con su texto y la validación final las cuenta como marcadas."""

from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime

from bson import ObjectId
from pydantic import ValidationError

from app.diagnosis import Diagnosis
from app.rules.base import Document, Fix
from app.rules.movies import (
    m01_title,
    m02_year,
    m03_runtime,
    m04_genres,
    m05_imdb_rating,
    m07_dedup,
    m08_imdb_votes,
    m09_rated,
)
from app.rules.reviews import (
    r01_date,
    r02_movie_id,
    r03_orphan,
    r04_junk_comment,
    r05_duplicate_vote,
    r06_rating,
    r07_future_date,
    r08_user,
)
from dcicflix_shared.contracts.documents import AuditEvent, Movie, Postconditions, Review

# Subirla fuerza una curación nueva en el próximo arranque (PLAN.md §4.2).
RULES_VERSION = 1

# M06 no está: solo detecta, y si alguna vez cuenta algo lo rechaza la validación final.
MOVIE_FIXES: tuple[tuple[str, Callable[[Document], bool], Callable[[Document], Fix]], ...] = (
    ("M01", m01_title.detect, m01_title.fix),
    ("M02", m02_year.detect, m02_year.fix),
    ("M03", m03_runtime.detect, m03_runtime.fix),
    ("M04", m04_genres.detect, m04_genres.fix),
    ("M05", m05_imdb_rating.detect, m05_imdb_rating.fix),
    ("M08", m08_imdb_votes.detect, m08_imdb_votes.fix),
    ("M09", m09_rated.detect, m09_rated.fix),
)


class CurationError(Exception):
    """Una postcondición que ninguna regla explica: publicar rompería el catálogo."""


def _plain(value: object) -> object:
    """Los ObjectId pasan a hex, como en las colecciones limpias y en la API."""
    if isinstance(value, ObjectId):
        return str(value)
    if isinstance(value, dict):
        return {key: _plain(inner) for key, inner in value.items()}
    if isinstance(value, list):
        return [_plain(inner) for inner in value]
    return value


@dataclass
class Audit:
    run_id: str
    now: datetime
    events: list[dict] = field(default_factory=list)
    corrections: defaultdict[str, Counter[str]] = field(
        default_factory=lambda: defaultdict(Counter)
    )

    def record(
        self,
        rule: str,
        entity: str,
        document: Document,
        fix: Fix,
        *,
        before: dict | None = None,
        after: dict | None = None,
    ) -> None:
        if before is None:
            before = {name: document.get(name) for name in fix.changes}
        event = AuditEvent(
            run_id=self.run_id,
            rule=rule,
            entity=entity,
            entity_id=str(document["_id"]),
            action=fix.action,
            before=_plain(before),
            after=_plain(after if after is not None else dict(fix.changes)),
            evidence=_plain(fix.evidence),
            ts=self.now,
        )
        self.events.append(event.model_dump())
        self.corrections[rule][fix.action] += 1

    def apply(self, rule: str, entity: str, document: Document, fix: Fix) -> dict:
        self.record(rule, entity, document, fix)
        return {**document, **fix.changes}


def clean_movies(movies: Iterable[Document], audit: Audit) -> list[dict]:
    """Pasos 2 y 3: normaliza cada película y recién después deduplica."""
    normalized = []
    for movie in movies:
        for rule, detect, fix in MOVIE_FIXES:
            if detect(movie):
                movie = audit.apply(rule, "movie", movie, fix(movie))
        normalized.append(dict(movie))

    canonical = m07_dedup.canonical_ids(normalized)
    duplicates: defaultdict[ObjectId, list[dict]] = defaultdict(list)
    for movie in normalized:
        if m07_dedup.detect(movie, canonical):
            duplicates[canonical[movie["_id"]]].append(movie)

    kept = []
    for movie in normalized:
        if movie["_id"] in duplicates:
            copies = duplicates[movie["_id"]]
            merge = m07_dedup.merge(movie, copies)
            for copy in copies:
                audit.record(
                    "M07",
                    "movie",
                    copy,
                    merge,
                    before={"title": copy.get("title"), "year": copy.get("year")},
                    after={"merged_into": movie["_id"]},
                )
            movie = {**movie, **merge.changes}
        if not m07_dedup.detect(movie, canonical):
            kept.append(movie)
    return kept


def clean_reviews(
    reviews: Iterable[Document], movies: Iterable[Document], audit: Audit
) -> list[dict]:
    """Pasos 4 a 7. Las eliminaciones (R08, R03) van primero para no auditar correcciones
    de reseñas que igual se borran; R03 usa el mapa canónico, así que una reseña que apunta
    a una copia duplicada no cuenta como huérfana."""
    canonical = {movie["_id"]: movie["_id"] for movie in movies}
    for movie in movies:
        canonical.update(dict.fromkeys(movie.get("merged_from", []), movie["_id"]))

    survivors = []
    for review in reviews:
        if r08_user.detect(review):
            fix = r08_user.fix(review)
            audit.record("R08", "review", review, fix, before={"user_id": review.get("user_id")})
            continue
        if r03_orphan.detect(review, canonical):
            fix = r03_orphan.fix(review)
            audit.record("R03", "review", review, fix, before={"movie_id": review.get("movie_id")})
            continue
        if r01_date.detect(review):
            review = audit.apply("R01", "review", review, r01_date.fix(review))
        if r02_movie_id.detect(review, canonical):
            review = audit.apply("R02", "review", review, r02_movie_id.fix(review, canonical))
        if r06_rating.detect(review):
            review = audit.apply("R06", "review", review, r06_rating.fix(review))
        if r07_future_date.detect(review, audit.now):
            audit.record("R07", "review", review, r07_future_date.fix(review))
        if r04_junk_comment.detect(review):
            fix = r04_junk_comment.fix(review)
            if fix.action == "deleted":
                audit.record("R04", "review", review, fix, before={"comment": review["comment"]})
                continue
            review = audit.apply("R04", "review", review, fix)
        survivors.append(dict(review))

    votes: defaultdict[tuple, list[dict]] = defaultdict(list)
    for review in survivors:
        votes[r05_duplicate_vote.vote_key(review, canonical)].append(review)
    kept = []
    for group in votes.values():
        winner = r05_duplicate_vote.pick_kept(group)
        for review in group:
            if review is not winner:
                audit.record("R05", "review", review, r05_duplicate_vote.fix(review, winner))
        kept.append(winner)
    return kept


def to_clean_movie(movie: Document) -> dict:
    clean = Movie.model_validate(_plain(dict(movie)))
    return {"_id": clean.id, **clean.model_dump(exclude={"id"})}


def to_clean_review(review: Document) -> dict:
    rating = review.get("rating")
    clean = Review.model_validate(
        {
            "_id": str(review["_id"]),
            "user_id": review["user_id"],
            "user_name": review.get("user_name"),
            "movie_id": str(review["movie_id"]),
            "rating": rating,
            "rating_source": "original" if rating is not None else None,
            "text": review.get("comment"),
            "date": review.get("date"),
            "source": "seed",
        }
    )
    return {"_id": clean.id, **clean.model_dump(exclude={"id"})}


def _convert(
    documents: Iterable[Document],
    convert: Callable[[Document], dict],
    entity: str,
    audit: Audit,
) -> list[dict]:
    """Lo que no entra en el contrato y ninguna regla corrigió queda fuera del catálogo y
    auditado como UNCLASSIFIED (PLAN.md §6.2)."""
    converted = []
    for document in documents:
        try:
            converted.append(convert(document))
        except ValidationError as error:
            errors = [f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in error.errors()]
            fix = Fix("deleted", evidence={"errors": errors})
            audit.record("UNCLASSIFIED", entity, document, fix, before={}, after={})
    return converted


@dataclass
class CleanCatalog:
    movies: list[dict]
    reviews: list[dict]
    postconditions: Postconditions


def validate(movies: list[dict], reviews: list[dict], audit: Audit, now: datetime) -> CleanCatalog:
    """Paso 9. Los detectores del diagnóstico corren sobre lo ya tratado y se suman al
    contrato, la integridad referencial y la unicidad, que no dependen de ellos."""
    after = Diagnosis(movies, now)
    for review in reviews:
        after.add_review(review)

    movie_docs = _convert(movies, to_clean_movie, "movie", audit)
    movie_ids = {movie["_id"] for movie in movie_docs}
    review_docs = _convert(reviews, to_clean_review, "review", audit)

    orphans = sum(1 for review in review_docs if review["movie_id"] not in movie_ids)
    votes = Counter((review["user_id"], review["movie_id"]) for review in review_docs)
    duplicates = sum(count - 1 for count in votes.values())
    if orphans or duplicates:
        raise CurationError(f"{orphans} orphan reviews and {duplicates} duplicate votes")

    postconditions = Postconditions(
        detectors=dict(after.counts),
        movies=len(movie_docs),
        reviews=len(review_docs),
        unclassified=sum(audit.corrections.get("UNCLASSIFIED", Counter()).values()),
        orphan_reviews=orphans,
        duplicate_votes=duplicates,
    )
    return CleanCatalog(movie_docs, review_docs, postconditions)


def to_user_review(review: Document) -> dict:
    clean = Review.model_validate(dict(review))
    return {"_id": clean.id, **clean.model_dump(exclude={"id"})}


def keep_user_reviews(
    catalog: CleanCatalog, user_reviews: Iterable[Document], audit: Audit
) -> CleanCatalog:
    """Los votos `source: user` no están en el crudo: sin esto, una curación nueva (al
    subir `RULES_VERSION`) los borraría con el rename de `reviews`. Ya vienen en forma
    limpia, así que no pasan por las reglas; solo se reubican sobre el catálogo nuevo."""
    canonical = {}
    for movie in catalog.movies:
        canonical[movie["_id"]] = movie["_id"]
        canonical.update(dict.fromkeys(movie["merged_from"], movie["_id"]))

    placed = []
    for review in user_reviews:
        movie_id = canonical.get(review["movie_id"])
        if movie_id is None:
            fix = r03_orphan.fix(review)
            audit.record("R03", "review", review, fix, before={"movie_id": review["movie_id"]})
            continue
        if movie_id != review["movie_id"]:
            review = audit.apply("R02", "review", review, Fix("remapped", {"movie_id": movie_id}))
        placed.append(review)

    # El voto del usuario reemplaza a la reseña seed de la misma película (D9).
    by_vote = {(review["user_id"], review["movie_id"]): review for review in catalog.reviews}
    for review in _convert(placed, to_user_review, "review", audit):
        by_vote[review["user_id"], review["movie_id"]] = review
    reviews = list(by_vote.values())
    postconditions = catalog.postconditions.model_copy(
        update={
            "reviews": len(reviews),
            "unclassified": sum(audit.corrections.get("UNCLASSIFIED", Counter()).values()),
        }
    )
    return CleanCatalog(catalog.movies, reviews, postconditions)


def diagnose(movies: list[Document], reviews: list[Document], now: datetime) -> dict[str, int]:
    """Paso 1: el "antes" de `audit_runs`."""
    diagnosis = Diagnosis(movies, now)
    for review in reviews:
        diagnosis.add_review(review)
    return dict(diagnosis.counts)
