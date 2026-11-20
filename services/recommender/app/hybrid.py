"""Fusión en dos etapas (PLAN.md §7.2): retrieval de candidatos y re-ranking con MMR."""

from collections import defaultdict
from dataclasses import dataclass

import numpy as np
from scipy.sparse import csr_matrix

from app.collaborative import SvdFactors
from app.content import pair_cosine

TOP_K_USER = 50
TOP_K_SIMILAR = 20

LIKED_MIN_RATING = 4
DISLIKED_MAX_RATING = 2
DISLIKE_WEIGHT = 0.5

CONTENT_CANDIDATES = 150
SVD_CANDIDATES = 100
GENRE_CANDIDATES = 30
TOP_GENRES = 3
POPULAR_CANDIDATES = 50
MMR_POOL = 200

ALPHA_MAX = 0.6
ALPHA_HALF_N = 10.0
GAMMA_PRIOR = 0.15
MMR_LAMBDA = 0.75

COVIS_MAX_WEIGHT = 0.5
COVIS_SUPPORT_HALF = 3.0

SIMILAR_BY_CONTENT = 0
SIMILAR_BY_COVIS = 1

REASON_SVD = "A usuarios con gustos parecidos les encantó"
REASON_POPULAR = "Popular en el catálogo"


@dataclass(slots=True)
class HybridIndex:
    titles: list[str]
    genres: list[list[str]]
    prior: np.ndarray
    popular_order: np.ndarray
    genre_popular: dict[str, np.ndarray]
    content_idx: np.ndarray
    content_score: np.ndarray
    tfidf: csr_matrix
    svd: SvdFactors | None


def alpha_for(n_ratings: int) -> float:
    """Peso de SVD: crece con las reseñas del usuario; con pocas manda el contenido."""
    return ALPHA_MAX * n_ratings / (n_ratings + ALPHA_HALF_N)


def _minmax(values: np.ndarray) -> np.ndarray:
    if values.size == 0:
        return values.astype(np.float32)
    low = float(values.min())
    span = float(values.max()) - low
    if span <= 1e-9:
        return np.zeros(values.size, dtype=np.float32)
    return ((values - low) / span).astype(np.float32)


def _first_unseen(ranked: np.ndarray, seen: np.ndarray, k: int) -> np.ndarray:
    return ranked[~seen[ranked]][:k]


def _top_by_score(scores: np.ndarray, allowed: np.ndarray, k: int) -> np.ndarray:
    pool = np.flatnonzero(allowed)
    if pool.size <= k:
        return pool
    top = np.argpartition(-scores[pool], k)[:k]
    return pool[top]


def preferred_genres(index: HybridIndex, ratings: dict[int, int]) -> list[str]:
    weight: dict[str, float] = defaultdict(float)
    for idx, rating in ratings.items():
        if rating >= LIKED_MIN_RATING:
            for genre in index.genres[idx]:
                weight[genre] += rating - 3
    if not weight:
        for idx, rating in ratings.items():
            if rating > DISLIKED_MAX_RATING:
                for genre in index.genres[idx]:
                    weight[genre] += 1.0
    return sorted(weight, key=lambda g: (-weight[g], g))[:TOP_GENRES]


def content_affinity(
    index: HybridIndex, ratings: dict[int, int], seen: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """Afinidad por vecinos de contenido de lo valorado: suma lo que gustó (r ≥ 4), resta
    a medias lo que no (r ≤ 2). Devuelve la afinidad y el ancla positiva más fuerte por
    película, ambas como vectores densos de largo N."""
    n_items = index.prior.size
    affinity = np.zeros(n_items, dtype=np.float32)
    best_anchor = np.full(n_items, -1, dtype=np.int32)
    if not ratings or index.content_idx.shape[1] == 0:
        return affinity, best_anchor

    anchors = np.fromiter(ratings, dtype=np.int32, count=len(ratings))
    stars = np.fromiter(ratings.values(), dtype=np.float32, count=len(ratings))
    weights = np.where(
        stars >= LIKED_MIN_RATING,
        stars - 3.0,
        np.where(stars <= DISLIKED_MAX_RATING, -(3.0 - stars) * DISLIKE_WEIGHT, 0.0),
    )
    keep = weights != 0
    anchors, weights = anchors[keep], weights[keep]
    if anchors.size == 0:
        return affinity, best_anchor

    neighbors = index.content_idx[anchors].ravel()
    contrib = (index.content_score[anchors] * weights[:, None]).ravel()
    owners = np.repeat(anchors, index.content_idx.shape[1])
    valid = neighbors >= 0
    valid[valid] = ~seen[neighbors[valid]]
    neighbors, contrib, owners = neighbors[valid], contrib[valid], owners[valid]
    np.add.at(affinity, neighbors, contrib)

    positive = contrib > 0
    order = np.lexsort((-contrib[positive], neighbors[positive]))
    ranked_neighbors = neighbors[positive][order]
    first = np.ones(ranked_neighbors.size, dtype=bool)
    first[1:] = ranked_neighbors[1:] != ranked_neighbors[:-1]
    best_anchor[ranked_neighbors[first]] = owners[positive][order][first]
    return affinity, best_anchor


def mmr_select(
    tfidf: csr_matrix, items: np.ndarray, relevance: np.ndarray, k: int, lam: float
) -> list[int]:
    """Maximal Marginal Relevance con coseno de contenido entre candidatos: penaliza
    una película casi igual a otra ya elegida. Devuelve posiciones dentro de `items`."""
    count = min(k, items.size)
    if lam >= 1.0 or tfidf.shape[1] == 0:
        return list(np.argsort(-relevance, kind="mergesort")[:count])
    vectors = tfidf[items]
    similarity = (vectors @ vectors.T).toarray()
    chosen: list[int] = []
    max_sim = np.zeros(items.size, dtype=np.float32)
    available = np.ones(items.size, dtype=bool)
    for _ in range(count):
        mmr = np.where(available, lam * relevance - (1.0 - lam) * max_sim, -np.inf)
        pick = int(np.argmax(mmr))
        chosen.append(pick)
        available[pick] = False
        np.maximum(max_sim, similarity[pick], out=max_sim)
    return chosen


def rank_for_user(
    index: HybridIndex,
    ratings: dict[int, int],
    user_params: tuple[float, np.ndarray] | None,
    k: int = TOP_K_USER,
    mmr_lambda: float = MMR_LAMBDA,
) -> list[tuple[int, float, str]]:
    n_items = index.prior.size
    seen = np.zeros(n_items, dtype=bool)
    if ratings:
        seen[np.fromiter(ratings, dtype=np.int32, count=len(ratings))] = True

    affinity, best_anchor = content_affinity(index, ratings, seen)
    predictions = None
    if index.svd is not None and user_params is not None:
        predictions = index.svd.predict_all(*user_params)

    genres = preferred_genres(index, ratings)
    pools = [_top_by_score(affinity, (affinity > 0) & ~seen, CONTENT_CANDIDATES)]
    if predictions is not None:
        pools.append(_top_by_score(predictions, index.svd.item_known & ~seen, SVD_CANDIDATES))
    pools.extend(
        _first_unseen(index.genre_popular[g], seen, GENRE_CANDIDATES)
        for g in genres
        if g in index.genre_popular
    )
    pools.append(_first_unseen(index.popular_order, seen, max(POPULAR_CANDIDATES, k)))
    candidates = np.unique(np.concatenate(pools)).astype(np.int32)
    if candidates.size == 0:
        return []

    alpha = alpha_for(len(ratings)) if predictions is not None else 0.0
    beta = 1.0 - alpha - GAMMA_PRIOR
    svd_signal = (
        _minmax(predictions[candidates])
        if predictions is not None
        else np.zeros(candidates.size, dtype=np.float32)
    )
    raw_affinity = affinity[candidates]
    scale = max(float(np.abs(raw_affinity).max()), 1e-9)
    content_signal = np.clip(raw_affinity / scale, -1.0, 1.0)
    parts = np.vstack(
        [
            alpha * svd_signal,
            beta * content_signal,
            GAMMA_PRIOR * _minmax(index.prior[candidates]),
        ]
    )
    score = parts.sum(axis=0)

    pool = np.argsort(-score, kind="mergesort")[:MMR_POOL]
    chosen = mmr_select(index.tfidf, candidates[pool], score[pool], k, mmr_lambda)

    ranked: list[tuple[int, float, str]] = []
    for position in chosen:
        j = int(pool[position])
        idx = int(candidates[j])
        svd_part, content_part, prior_part = (float(x) for x in parts[:, j])
        if content_part > 0 and content_part >= max(svd_part, prior_part) and best_anchor[idx] >= 0:
            reason = f"Porque valoraste alto {index.titles[best_anchor[idx]]}"
        elif svd_part > prior_part and svd_part > 0:
            reason = REASON_SVD
        else:
            genre = next((g for g in genres if g in index.genres[idx]), None)
            reason = f"Popular en {genre}" if genre else REASON_POPULAR
        ranked.append((idx, round(float(score[j]), 6), reason))
    return ranked


def blend_similar(
    content_idx: np.ndarray,
    content_score: np.ndarray,
    covis_idx: np.ndarray,
    covis_score: np.ndarray,
    covis_support: np.ndarray,
    tfidf: csr_matrix,
    k: int = TOP_K_SIMILAR,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Similares = contenido + co-visualización; el peso de la co-visualización crece con
    su soporte y es cero donde no hay (PLAN.md §7.2). Devuelve (idx, score, tipo)."""
    n_items = content_idx.shape[0]
    out_idx = np.full((n_items, k), -1, dtype=np.int32)
    out_score = np.zeros((n_items, k), dtype=np.float32)
    out_kind = np.full((n_items, k), SIMILAR_BY_CONTENT, dtype=np.uint8)
    kc = min(k, content_idx.shape[1])
    out_idx[:, :kc] = content_idx[:, :kc]
    out_score[:, :kc] = content_score[:, :kc]

    with_covis = np.flatnonzero(covis_idx[:, 0] >= 0) if n_items else np.zeros(0, np.int64)
    if with_covis.size == 0:
        return out_idx, out_score, out_kind

    rows = np.repeat(with_covis, covis_idx.shape[1])
    cols = covis_idx[with_covis].ravel()
    valid = cols >= 0
    # Los pares de co-visualización casi nunca están en el top-50 de contenido: se
    # calcula su coseno exacto en vez de asumir cero.
    pair_content = pair_cosine(tfidf, rows[valid], cols[valid])
    pair_offsets = np.concatenate([[0], np.cumsum((covis_idx[with_covis] >= 0).sum(axis=1))])

    for n, item in enumerate(with_covis):
        merged: dict[int, tuple[float, int]] = {
            int(j): (float(s), SIMILAR_BY_CONTENT)
            for j, s in zip(content_idx[item], content_score[item], strict=True)
            if j >= 0
        }
        start = pair_offsets[n]
        for offset, (j, covis, support) in enumerate(
            zip(covis_idx[item], covis_score[item], covis_support[item], strict=True)
        ):
            if j < 0:
                break
            content = float(pair_content[start + offset])
            weight = COVIS_MAX_WEIGHT * support / (support + COVIS_SUPPORT_HALF)
            # Unión acotada en [0, 1]: el soporte comunitario solo suma sobre el contenido.
            blended = content + (1.0 - content) * weight * float(covis)
            kind = (
                SIMILAR_BY_COVIS
                if weight * covis > (1.0 - weight) * content
                else SIMILAR_BY_CONTENT
            )
            merged[int(j)] = (blended, kind)
        top = sorted(merged.items(), key=lambda kv: -kv[1][0])[:k]
        out_idx[item] = -1
        out_score[item] = 0.0
        out_kind[item] = SIMILAR_BY_CONTENT
        for col, (j, (score, kind)) in enumerate(top):
            out_idx[item, col] = j
            out_score[item, col] = score
            out_kind[item, col] = kind
    return out_idx, out_score, out_kind
