from collections import defaultdict

import numpy as np

from app.catalog import MovieRecord

BAYESIAN_SMOOTHING_M = 5.0
IMDB_VOTES_CAP = 200.0
IMDB_VOTE_SCALE = 0.05
GENRE_POPULAR_K = 100


def bayesian_prior(
    movies: list[MovieRecord], ratings_by_idx: dict[int, list[int]]
) -> tuple[np.ndarray, np.ndarray]:
    """WR = v/(v+m)·R + m/(v+m)·C (PLAN.md §7.2) con R y v mezclando comunidad e IMDb.

    Los votos de IMDb se topean y escalan: con miles de votos externos el prior
    taparía por completo a las ~3 reseñas por película de la comunidad."""
    n_movies = len(movies)
    if n_movies == 0:
        return np.zeros(0, dtype=np.float32), np.zeros(0, dtype=np.int32)

    raw_v = np.zeros(n_movies, dtype=np.float64)
    raw_sum = np.zeros(n_movies, dtype=np.float64)
    for idx, movie in enumerate(movies):
        community = ratings_by_idx.get(idx, [])
        imdb_eff = 0.0
        imdb_total = 0.0
        if movie.imdb_rating is not None and movie.imdb_votes:
            imdb_eff = min(float(movie.imdb_votes), IMDB_VOTES_CAP) * IMDB_VOTE_SCALE
            imdb_total = imdb_eff * (1.0 + 0.4 * float(movie.imdb_rating))
        raw_v[idx] = len(community) + imdb_eff
        raw_sum[idx] = sum(community) + imdb_total

    has_votes = raw_v > 0
    global_c = float(raw_sum[has_votes].sum() / raw_v[has_votes].sum()) if has_votes.any() else 3.5
    weighted_r = np.where(has_votes, raw_sum / np.maximum(raw_v, 1e-9), global_c)
    shrink = raw_v / (raw_v + BAYESIAN_SMOOTHING_M)
    wr = shrink * weighted_r + (1.0 - shrink) * global_c
    prior = np.clip((wr - 1.0) / 4.0, 0.0, 1.0).astype(np.float32)
    popular_order = np.argsort(-prior, kind="mergesort").astype(np.int32)
    return prior, popular_order


def popular_by_genre(
    movies: list[MovieRecord], popular_order: np.ndarray, k: int = GENRE_POPULAR_K
) -> dict[str, np.ndarray]:
    ranked: dict[str, list[int]] = defaultdict(list)
    for idx in popular_order:
        for genre in movies[idx].genres:
            bucket = ranked[genre]
            if len(bucket) < k:
                bucket.append(int(idx))
    return {genre: np.asarray(idxs, dtype=np.int32) for genre, idxs in ranked.items()}
