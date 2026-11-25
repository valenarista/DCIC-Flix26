"""L01 (PLAN.md §6.3): imputa con el LLM el rating de las reseñas que llegan sin él al final
del pipeline.

Las reseñas se agrupan por texto normalizado y el modelo se consulta una vez por grupo: el
dataset repite textos de plantilla, y así la inferencia del cold start baja a menos de la
mitad sin cambiar qué recibe el modelo. Cada reseña igual tiene su propio evento en
`audit_events`. El prompt, el few-shot y la concurrencia los comparte la calibración."""

import asyncio
import logging
import random
import re
import statistics
from collections import Counter, defaultdict
from collections.abc import Awaitable, Callable, Iterable, Sequence
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, Field

from app.pipeline import Audit
from app.rules.reviews import l01_rating
from dcicflix_shared.contracts.documents import Imputation, LlmEvidence, RatingMetrics
from dcicflix_shared.llm import LlmClient, LlmInvalidResponseError

TASK = "l01"
# Subirla cuando cambie la rúbrica o el formato del few-shot: entra en la clave de la caché.
PROMPT_VERSION = 1
SEED = 2026
STARS = range(1, 6)

# Las reseñas que declaran la nota ("A well-earned 4 stars") no sirven de ejemplo ni para
# calibrar: con ellas se mide si el modelo lee un número, no si interpreta el tono (ADR 0001).
RATING_IN_TEXT = re.compile(
    r"\b(?:\d+(?:[.,]\d+)?|zero|one|two|three|four|five|ten)\s*-?\s*"
    r"(?:stars?\b|/\s*\d+|out of\b)",
    re.IGNORECASE,
)

RUBRIC = """You infer the star rating (1 to 5) that the author of a movie review gave.
1: strongly negative, the author regrets watching it.
2: mostly negative, with a few redeeming points.
3: mixed or lukewarm: watchable, decent, forgettable.
4: clearly positive, with minor reservations.
5: enthusiastic, no meaningful flaws.
Answer only with JSON: "rating" (integer 1-5), "confidence" (number 0-1) and
"rationale" (at most 25 words)."""

Progress = Callable[[int, int], Awaitable[None]]

logger = logging.getLogger(__name__)


class RatingInference(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rating: int = Field(ge=1, le=5)
    confidence: float = Field(ge=0, le=1)
    rationale: str


@dataclass(frozen=True)
class Example:
    id: str
    text: str
    rating: int


def example_pool(rated: Iterable[Example], excluded: set[str]) -> dict[int, list[Example]]:
    """Un ejemplo por texto distinto, agrupados por estrella. Quedan fuera los textos que
    hay que imputar (verlos en el prompt sería darle la respuesta al modelo y inflar la
    calibración) y los que aparecen con más de un rating, que no tienen respuesta única."""
    by_text: defaultdict[str, list[Example]] = defaultdict(list)
    for example in rated:
        key = l01_rating.normalize_text(example.text)
        if key not in excluded and not RATING_IN_TEXT.search(example.text):
            by_text[key].append(example)
    pool: defaultdict[int, list[Example]] = defaultdict(list)
    for group in by_text.values():
        if len({example.rating for example in group}) == 1:
            pool[group[0].rating].append(min(group, key=lambda example: example.id))
    return {star: sorted(examples, key=lambda e: e.id) for star, examples in pool.items()}


def pick_few_shot(pool: dict[int, list[Example]]) -> list[Example]:
    rng = random.Random(SEED)
    return [rng.choice(pool[star]) for star in STARS if pool.get(star)]


def build_system_prompt(few_shot: Sequence[Example]) -> str:
    examples = "\n".join(f'Review: "{e.text.strip()}"\nRating: {e.rating}' for e in few_shot)
    return f"{RUBRIC}\n\nExamples:\n{examples}"


def user_prompt(text: str) -> str:
    return f'Review: "{text.strip()}"'


async def infer_all(
    llm: LlmClient,
    system: str,
    texts: Sequence[str],
    concurrency: int,
    on_done: Callable[[int], Awaitable[None]] | None = None,
) -> list[RatingInference | None]:
    """`None` es una respuesta que no validó ni con los reintentos del cliente. Cualquier
    otro error (Ollama caído, modelo inexistente) corta todo: la curación falla, el compose
    la relanza y lo ya inferido sale de `llm_cache`."""
    semaphore = asyncio.Semaphore(concurrency)
    results: list[RatingInference | None] = [None] * len(texts)
    done = 0

    async def infer(index: int, text: str) -> None:
        nonlocal done
        async with semaphore:
            try:
                results[index] = await llm.complete(
                    RatingInference,
                    task=TASK,
                    prompt_version=PROMPT_VERSION,
                    system=system,
                    user=user_prompt(text),
                )
            except LlmInvalidResponseError:
                logger.warning("no valid rating for text %d of %d", index + 1, len(texts))
        done += 1
        if on_done is not None:
            await on_done(done)

    try:
        async with asyncio.TaskGroup() as group:
            for index, text in enumerate(texts):
                group.create_task(infer(index, text))
    except ExceptionGroup as failure:
        # Con varios pedidos en vuelo pueden fallar juntos por la misma causa (Ollama caído):
        # se propaga el primero para que el error de la corrida sea legible.
        raise failure.exceptions[0] from None
    return results


def rating_metrics(pairs: Sequence[tuple[int, int | None]]) -> RatingMetrics:
    """Pares (rating conocido, rating inferido o None si no se resolvió)."""
    resolved = [(expected, predicted) for expected, predicted in pairs if predicted is not None]
    confusion = [[0] * len(STARS) for _ in STARS]
    for expected, predicted in resolved:
        confusion[expected - 1][predicted - 1] += 1
    n = len(pairs)
    return RatingMetrics(
        n=n,
        exact=sum(e == p for e, p in resolved) / n if n else None,
        within_1=sum(abs(e - p) <= 1 for e, p in resolved) / n if n else None,
        mae=statistics.fmean(abs(e - p) for e, p in resolved) if resolved else None,
        unresolved=n - len(resolved),
        confusion=confusion,
    )


@dataclass
class Imputer:
    llm: LlmClient
    concurrency: int
    # Solo para desarrollar sin esperar la corrida completa: los textos que no entran
    # quedan marcados como `skipped` y la reseña se publica sin rating.
    text_limit: int | None = None

    async def run(
        self, reviews: list[dict], audit: Audit, on_progress: Progress
    ) -> tuple[list[dict], Imputation]:
        groups: defaultdict[str, list[dict]] = defaultdict(list)
        rated = []
        for review in reviews:
            if l01_rating.detect(review):
                groups[l01_rating.normalize_text(review["comment"])].append(review)
            elif review.get("rating") is not None and isinstance(review.get("comment"), str):
                rated.append(Example(str(review["_id"]), review["comment"], review["rating"]))

        few_shot = pick_few_shot(example_pool(rated, set(groups)))
        system = build_system_prompt(few_shot)
        ordered = sorted(groups.items(), key=lambda item: min(r["_id"] for r in item[1]))
        representatives = [min(group, key=lambda r: r["_id"]) for _, group in ordered]
        attempted = len(ordered) if self.text_limit is None else min(self.text_limit, len(ordered))

        await on_progress(0, attempted)
        inferences = await infer_all(
            self.llm,
            system,
            [review["comment"] for review in representatives[:attempted]],
            self.concurrency,
            lambda done: on_progress(done, attempted),
        )

        known: defaultdict[str, set[int]] = defaultdict(set)
        for example in rated:
            known[l01_rating.normalize_text(example.text)].add(example.rating)

        imputed: dict[object, dict] = {}
        stars: Counter[int] = Counter()
        agreement: list[tuple[int, int | None]] = []
        unresolved = 0
        for index, ((key, group), representative) in enumerate(
            zip(ordered, representatives, strict=True)
        ):
            inference = inferences[index] if index < attempted else None
            if index < attempted and len(known[key]) == 1:
                predicted = inference.rating if inference else None
                agreement.append((next(iter(known[key])), predicted))
            evidence = LlmEvidence(
                model=self.llm.model,
                prompt_version=PROMPT_VERSION,
                confidence=inference.confidence if inference else None,
                rationale=inference.rationale if inference else None,
                text_hash=l01_rating.text_hash(representative["comment"]),
                group_size=len(group),
                representative=str(representative["_id"]),
                reason=None
                if inference
                else "invalid_response"
                if index < attempted
                else "skipped",
            ).model_dump()
            if inference:
                fix = l01_rating.fix(inference.rating, evidence)
            else:
                fix = l01_rating.flag(evidence)
            for review in group:
                before = {"rating": None, "comment": review["comment"]}
                audit.record("L01", "review", review, fix, before=before)
                if inference:
                    imputed[review["_id"]] = {**review, **fix.changes}
                    stars[inference.rating] += 1
                else:
                    unresolved += 1

        summary = Imputation(
            model=self.llm.model,
            prompt_version=PROMPT_VERSION,
            system_prompt=system,
            few_shot_ids=[example.id for example in few_shot],
            reviews=sum(len(group) for group in groups.values()),
            texts=len(groups),
            imputed=len(imputed),
            unresolved=unresolved,
            stars=[stars[star] for star in STARS],
            template_agreement=rating_metrics(agreement) if agreement else None,
        )
        return [imputed.get(review["_id"], review) for review in reviews], summary
