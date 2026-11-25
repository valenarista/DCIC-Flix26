"""Calibración de L01 (PLAN.md §6.3): se le ocultan los ratings a una muestra estratificada
de reseñas que sí lo tienen y se compara lo que infiere el modelo.

Corre después de `catalog.cleaned` para no alargar el cold start, y lee el catálogo ya
publicado: si el curator muere a mitad, al relanzarse la curación figura terminada y la
calibración se retoma desde acá, con lo ya inferido en `llm_cache`."""

import logging
import random
import re

from pymongo.asynchronous.database import AsyncDatabase

from app.imputation import SEED, STARS, Example, example_pool, infer_all, rating_metrics
from app.rules.reviews import l01_rating
from dcicflix_shared.contracts.documents import AuditRun, Calibration, Imputation
from dcicflix_shared.llm import LlmClient

# El dataset antepone esto a textos de otra plantilla y les deja un rating que no tiene que
# ver con el texto ("an instant classic" con 3 estrellas). Ninguna reseña a imputar lo tiene,
# pero como son textos únicos dominaban la muestra de 3 y 4 estrellas: se medía el ruido del
# dataset, no al modelo. No se filtra en el few-shot para no cambiar el prompt ya medido.
CONTRADICTED_TEXT = re.compile(r"^\s*update:\s*changed my mind", re.IGNORECASE)

logger = logging.getLogger(__name__)


def pick_sample(pool: dict[int, list[Example]], per_star: int) -> list[Example]:
    rng = random.Random(SEED)
    sample = []
    for star in STARS:
        candidates = pool.get(star, [])
        sample.extend(rng.sample(candidates, min(per_star, len(candidates))))
    return sample


async def calibrate(
    db: AsyncDatabase, llm: LlmClient, imputation: Imputation, *, per_star: int, concurrency: int
) -> Calibration:
    rated, excluded = [], set()
    few_shot_ids = set(imputation.few_shot_ids)
    for review in await db.reviews.find({"source": "seed"}).to_list():
        text = review.get("text")
        if text is None:
            continue
        if CONTRADICTED_TEXT.match(text):
            continue
        if review["rating_source"] == "original" and str(review["_id"]) not in few_shot_ids:
            rated.append(Example(str(review["_id"]), text, review["rating"]))
        else:
            # Los textos imputados y los del few-shot: el modelo ya los vio.
            excluded.add(l01_rating.normalize_text(text))

    sample = pick_sample(example_pool(rated, excluded), per_star)
    inferences = await infer_all(
        llm, imputation.system_prompt, [example.text for example in sample], concurrency
    )
    pairs = [
        (example.rating, inference.rating if inference else None)
        for example, inference in zip(sample, inferences, strict=True)
    ]
    return Calibration(
        model=llm.model,
        prompt_version=imputation.prompt_version,
        per_star=per_star,
        metrics=rating_metrics(pairs),
    )


async def calibrate_run(
    db: AsyncDatabase, llm: LlmClient, run_id: str, *, per_star: int, concurrency: int
) -> None:
    document = await db.audit_runs.find_one({"run_id": run_id})
    if document is None or per_star == 0:
        return
    run = AuditRun.model_validate(document)
    if run.imputation is None or run.calibration is not None:
        return
    calibration = await calibrate(
        db, llm, run.imputation, per_star=per_star, concurrency=concurrency
    )
    await db.audit_runs.update_one(
        {"run_id": run_id}, {"$set": {"calibration": calibration.model_dump()}}
    )
    metrics = calibration.metrics
    logger.info(
        "calibration of %s: n=%d exact=%s within_1=%s mae=%s",
        run_id,
        metrics.n,
        metrics.exact,
        metrics.within_1,
        metrics.mae,
    )
