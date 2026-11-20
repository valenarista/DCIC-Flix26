"""Evaluación offline reproducible (PLAN.md §7.6).

    docker compose run --rm recommender python -m app.eval

Split temporal por usuario (su último 20 % de reseñas es test), se entrena con el resto
y se comparan popularidad, contenido, SVD e híbrido sobre las mismas métricas."""

import argparse
import asyncio
import logging
import math
import sys
import zlib
from collections import defaultdict
from collections.abc import Callable

import numpy as np

from app.catalog import CatalogSnapshot, ReviewRecord, load_clean_catalog
from app.config import Settings
from app.hybrid import TOP_K_USER, content_affinity, rank_for_user
from app.model import RecommenderModel
from dcicflix_shared.logging import setup_logging
from dcicflix_shared.mongo import connect_mongo

TEST_FRACTION = 0.2
K = 10
RELEVANT_MIN_RATING = 4

logger = logging.getLogger(__name__)

Strategy = Callable[[RecommenderModel, str, np.ndarray, int], list[int]]


def temporal_split(
    catalog: CatalogSnapshot, test_fraction: float = TEST_FRACTION
) -> tuple[CatalogSnapshot, dict[str, list[ReviewRecord]]]:
    by_user: dict[str, list[ReviewRecord]] = defaultdict(list)
    for review in catalog.reviews:
        by_user[review.user_id].append(review)

    train: list[ReviewRecord] = []
    test: dict[str, list[ReviewRecord]] = {}
    for user_id, reviews in by_user.items():
        reviews.sort(key=lambda r: (r.date, r.movie_id))
        n_test = max(1, round(len(reviews) * test_fraction)) if len(reviews) > 1 else 0
        cut = len(reviews) - n_test
        train.extend(reviews[:cut])
        if n_test:
            test[user_id] = reviews[cut:]
    return CatalogSnapshot(movies=catalog.movies, reviews=train), test


def _first_unseen(order: np.ndarray, seen: np.ndarray, k: int) -> list[int]:
    return [int(i) for i in order[~seen[order]][:k]]


def random_strategy(model: RecommenderModel, user_id: str, seen: np.ndarray, k: int) -> list[int]:
    rng = np.random.default_rng(zlib.crc32(user_id.encode()))
    return _first_unseen(rng.permutation(len(model.cards)), seen, k)


def popularity_strategy(model: RecommenderModel, _: str, seen: np.ndarray, k: int) -> list[int]:
    return _first_unseen(model.index.popular_order, seen, k)


def content_strategy(model: RecommenderModel, user_id: str, seen: np.ndarray, k: int) -> list[int]:
    affinity, _ = content_affinity(model.index, model.user_ratings.get(user_id, {}), seen)
    order = np.argsort(-affinity, kind="mergesort")
    picked = [int(i) for i in order[:k] if affinity[i] > 0]
    fill = _first_unseen(model.index.popular_order, seen, k + len(picked))
    return (picked + [i for i in fill if i not in picked])[:k]


def svd_strategy(model: RecommenderModel, user_id: str, seen: np.ndarray, k: int) -> list[int]:
    svd = model.index.svd
    params = svd.user_params(user_id) if svd else None
    if params is None:
        return popularity_strategy(model, user_id, seen, k)
    predictions = np.where(seen, -np.inf, svd.predict_all(*params))
    return [int(i) for i in np.argsort(-predictions, kind="mergesort")[:k] if not seen[i]]


def hybrid_without_mmr_strategy(
    model: RecommenderModel, user_id: str, _: np.ndarray, k: int
) -> list[int]:
    svd = model.index.svd
    ratings = model.user_ratings.get(user_id, {})
    params = svd.user_params(user_id) if svd else None
    return [idx for idx, _, _ in rank_for_user(model.index, ratings, params, k, mmr_lambda=1.0)]


def hybrid_strategy(model: RecommenderModel, user_id: str, _: np.ndarray, k: int) -> list[int]:
    if k <= TOP_K_USER:
        return [idx for idx, _, _ in model.user_top_k.get(user_id, [])[:k]]
    svd = model.index.svd
    ratings = model.user_ratings.get(user_id, {})
    params = svd.user_params(user_id) if svd else None
    return [idx for idx, _, _ in rank_for_user(model.index, ratings, params, k)]


STRATEGIES: dict[str, Strategy] = {
    "azar": random_strategy,
    "popularidad": popularity_strategy,
    "contenido": content_strategy,
    "svd": svd_strategy,
    "híbrido sin MMR": hybrid_without_mmr_strategy,
    "híbrido": hybrid_strategy,
}


def _ndcg(ranked: list[int], relevant: set[int], k: int) -> float:
    dcg = sum(1.0 / math.log2(pos + 2) for pos, idx in enumerate(ranked[:k]) if idx in relevant)
    ideal = sum(1.0 / math.log2(pos + 2) for pos in range(min(len(relevant), k)))
    return dcg / ideal if ideal else 0.0


def _intra_list_diversity(model: RecommenderModel, ranked: list[int]) -> float:
    if len(ranked) < 2 or model.index.tfidf.shape[1] == 0:
        return 0.0
    vectors = model.index.tfidf[ranked]
    sims = (vectors @ vectors.T).toarray()
    n = len(ranked)
    mean_pairwise = (sims.sum() - np.trace(sims)) / (n * (n - 1))
    return float(1.0 - mean_pairwise)


def _rating_metrics(model: RecommenderModel, test: dict[str, list[ReviewRecord]]) -> dict:
    svd = model.index.svd
    errors_svd: list[float] = []
    errors_mean: list[float] = []
    for user_id, reviews in test.items():
        params = svd.user_params(user_id) if svd else None
        for review in reviews:
            idx = model.id_to_idx.get(review.movie_id)
            if idx is None or svd is None:
                continue
            if params is None:
                prediction = svd.global_mean
            else:
                bias, vector = params
                prediction = (
                    svd.global_mean + bias + svd.item_bias[idx] + svd.item_factors[idx] @ vector
                )
            errors_svd.append(float(np.clip(prediction, 1.0, 5.0)) - review.rating)
            errors_mean.append(svd.global_mean - review.rating)
    if not errors_svd:
        return {}
    svd_err = np.asarray(errors_svd)
    mean_err = np.asarray(errors_mean)
    return {
        "svd": {"rmse": float(np.sqrt((svd_err**2).mean())), "mae": float(np.abs(svd_err).mean())},
        "media global": {
            "rmse": float(np.sqrt((mean_err**2).mean())),
            "mae": float(np.abs(mean_err).mean()),
        },
        "pairs": len(errors_svd),
    }


def _mean(values: list[float]) -> float:
    return float(np.mean(values)) if values else 0.0


def evaluate(
    catalog: CatalogSnapshot,
    k: int = K,
    *,
    svd_grid: dict[str, list[float]] | None = None,
) -> dict:
    if k <= 0:
        raise ValueError("k must be positive")
    train, test = temporal_split(catalog)
    logger.info("temporal split: %d train reviews, %d test users", len(train.reviews), len(test))
    model = RecommenderModel.train(train, "offline-eval", svd_grid=svd_grid)
    n_items = len(model.cards)

    relevant_by_user: dict[str, set[int]] = {}
    for user_id, reviews in test.items():
        relevant = {
            model.id_to_idx[r.movie_id]
            for r in reviews
            if r.rating >= RELEVANT_MIN_RATING and r.movie_id in model.id_to_idx
        }
        if relevant and user_id in model.user_ratings:
            relevant_by_user[user_id] = relevant

    ranking: dict[str, dict[str, float]] = {}
    for name, strategy in STRATEGIES.items():
        precision, recall, ndcg, diversity = [], [], [], []
        recommended: set[int] = set()
        for user_id, relevant in relevant_by_user.items():
            seen = np.zeros(n_items, dtype=bool)
            seen[list(model.user_ratings[user_id])] = True
            ranked = strategy(model, user_id, seen, k)
            hits = sum(1 for idx in ranked[:k] if idx in relevant)
            precision.append(hits / k)
            recall.append(hits / len(relevant))
            ndcg.append(_ndcg(ranked, relevant, k))
            diversity.append(_intra_list_diversity(model, ranked[:k]))
            recommended.update(ranked[:k])
        ranking[name] = {
            f"precision@{k}": _mean(precision),
            f"recall@{k}": _mean(recall),
            f"ndcg@{k}": _mean(ndcg),
            "coverage": len(recommended) / n_items if n_items else 0.0,
            "diversity": _mean(diversity),
        }
        logger.info("evaluated strategy %s", name)

    return {
        "k": k,
        "train_reviews": len(train.reviews),
        "test_reviews": sum(len(v) for v in test.values()),
        "evaluated_users": len(relevant_by_user),
        "svd_params": model.index.svd.params if model.index.svd else {},
        "rating": _rating_metrics(model, test),
        "ranking": ranking,
    }


def format_markdown(report: dict) -> str:
    k = report["k"]
    lines = [
        f"Split temporal 80/20 por usuario: {report['train_reviews']} reseñas de "
        f"entrenamiento, {report['test_reviews']} de test, {report['evaluated_users']} "
        f"usuarios con al menos una relevante (rating ≥ {RELEVANT_MIN_RATING}) en test.",
        "",
        f"| Estrategia | Precision@{k} | Recall@{k} | NDCG@{k} | Cobertura | Diversidad |",
        "|---|---|---|---|---|---|",
    ]
    for name, m in report["ranking"].items():
        lines.append(
            f"| {name} | {m[f'precision@{k}']:.4f} | {m[f'recall@{k}']:.4f} | "
            f"{m[f'ndcg@{k}']:.4f} | {m['coverage']:.2%} | {m['diversity']:.3f} |"
        )
    rating = report["rating"]
    if rating:
        lines += [
            "",
            f"| Predicción de rating ({rating['pairs']} pares) | RMSE | MAE |",
            "|---|---|---|",
            f"| media global | {rating['media global']['rmse']:.4f} | "
            f"{rating['media global']['mae']:.4f} |",
            f"| SVD | {rating['svd']['rmse']:.4f} | {rating['svd']['mae']:.4f} |",
        ]
    return "\n".join(lines) + "\n"


async def _load_catalog(settings: Settings) -> CatalogSnapshot:
    client = await connect_mongo(settings.mongo_uri)
    try:
        return await load_clean_catalog(client[settings.mongo_db])
    finally:
        await client.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluación offline del recomendador")
    parser.add_argument("--k", type=int, default=K)
    args = parser.parse_args()
    if args.k <= 0:
        parser.error("--k debe ser mayor a 0")

    settings = Settings()
    setup_logging(f"{settings.service_name}-eval", settings.log_level)
    catalog = asyncio.run(_load_catalog(settings))
    sys.stdout.write(format_markdown(evaluate(catalog, args.k)))


if __name__ == "__main__":
    main()
