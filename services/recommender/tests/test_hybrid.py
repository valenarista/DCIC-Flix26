import numpy as np
from scipy.sparse import csr_matrix

from app import hybrid
from app.collaborative import SvdFactors
from app.hybrid import (
    REASON_POPULAR,
    REASON_SVD,
    SIMILAR_BY_CONTENT,
    SIMILAR_BY_COVIS,
    HybridIndex,
    alpha_for,
    blend_similar,
    content_affinity,
    mmr_select,
    preferred_genres,
    rank_for_user,
)

GENRES = [["Drama"], ["Drama"], ["Comedy"], ["Comedy"], ["Horror"], ["Horror"]]


def _index(svd: SvdFactors | None = None) -> HybridIndex:
    """Seis películas en tres pares de vecinos de contenido: 0-1, 2-3 y 4-5."""
    prior = np.linspace(0.9, 0.4, 6).astype(np.float32)
    return HybridIndex(
        titles=[f"Movie {i}" for i in range(6)],
        genres=GENRES,
        prior=prior,
        popular_order=np.argsort(-prior).astype(np.int32),
        genre_popular={
            "Drama": np.array([0, 1], dtype=np.int32),
            "Comedy": np.array([2, 3], dtype=np.int32),
            "Horror": np.array([4, 5], dtype=np.int32),
        },
        content_idx=np.array([[1, 2], [0, 3], [3, 0], [2, 1], [5, -1], [4, -1]], dtype=np.int32),
        content_score=np.array(
            [[0.9, 0.1], [0.9, 0.1], [0.8, 0.1], [0.8, 0.1], [0.7, 0.0], [0.7, 0.0]],
            dtype=np.float32,
        ),
        tfidf=csr_matrix(np.eye(6, dtype=np.float32)),
        svd=svd,
    )


def test_alpha_grows_with_the_number_of_reviews():
    assert alpha_for(0) == 0.0
    assert alpha_for(2) < alpha_for(10) < alpha_for(100) < hybrid.ALPHA_MAX


def test_content_affinity_rewards_liked_and_penalizes_disliked_neighbors():
    index = _index()
    seen = np.zeros(6, dtype=bool)
    seen[[0, 2]] = True
    affinity, best_anchor = content_affinity(index, {0: 5, 2: 1}, seen)

    assert affinity[1] > 0
    assert best_anchor[1] == 0
    assert affinity[3] < 0
    assert best_anchor[3] == -1
    assert affinity[0] == affinity[2] == 0


def test_rank_without_svd_excludes_seen_and_explains_each_item():
    ranked = rank_for_user(_index(), {0: 5}, None, k=5)
    ids = [idx for idx, _, _ in ranked]
    reasons = dict((idx, reason) for idx, _, reason in ranked)

    assert 0 not in ids
    assert ids[0] == 1
    assert reasons[1] == "Porque valoraste alto Movie 0"
    assert all(reasons[i] in {"Popular en Drama", "Popular en el catálogo"} for i in ids[1:])


def test_rank_explains_items_driven_by_svd(monkeypatch):
    monkeypatch.setattr(hybrid, "ALPHA_HALF_N", 1e-6)
    item_factors = np.array([[0.0], [0.0], [0.0], [0.0], [0.0], [2.0]], dtype=np.float32)
    svd = SvdFactors(
        global_mean=3.0,
        user_index={"usr_0001": 0},
        user_factors=np.array([[1.0]], dtype=np.float32),
        user_bias=np.zeros(1, dtype=np.float32),
        item_factors=item_factors,
        item_bias=np.zeros(6, dtype=np.float32),
        item_known=np.ones(6, dtype=bool),
        reg=0.1,
        params={},
        cv_rmse=None,
    )
    ranked = rank_for_user(_index(svd), {0: 3}, svd.user_params("usr_0001"), k=3)
    assert ranked[0][0] == 5
    assert ranked[0][2] == REASON_SVD


def test_mmr_skips_a_near_duplicate_of_an_already_chosen_item():
    tfidf = csr_matrix(np.array([[1.0, 0.0], [1.0, 0.0], [0.0, 1.0]], dtype=np.float32))
    items = np.array([0, 1, 2])
    relevance = np.array([1.0, 0.95, 0.6], dtype=np.float32)

    assert mmr_select(tfidf, items, relevance, k=3, lam=0.5) == [0, 2, 1]
    assert mmr_select(tfidf, items, relevance, k=3, lam=1.0) == [0, 1, 2]


def test_blend_similar_promotes_covisited_pairs_only_where_they_exist():
    tfidf = csr_matrix(
        np.array(
            [[1.0, 0.0, 0.0], [0.5, 0.866, 0.0], [0.4, 0.0, 0.9165], [0.0, 0.0, 1.0]],
            dtype=np.float32,
        )
    )
    content_idx = np.array([[1, 2], [0, 2], [3, 0], [2, 1]], dtype=np.int32)
    content_score = np.array([[0.5, 0.4], [0.5, 0.3], [0.9, 0.4], [0.9, 0.3]], dtype=np.float32)
    covis_idx = np.array([[2], [-1], [-1], [-1]], dtype=np.int32)
    covis_score = np.array([[0.9], [0.0], [0.0], [0.0]], dtype=np.float32)
    covis_support = np.array([[10], [0], [0], [0]], dtype=np.int16)

    idx, score, kind = blend_similar(
        content_idx, content_score, covis_idx, covis_score, covis_support, tfidf, k=2
    )

    assert list(idx[0]) == [2, 1]
    assert kind[0, 0] == SIMILAR_BY_COVIS
    assert kind[0, 1] == SIMILAR_BY_CONTENT
    assert score[0, 0] > 0.5
    assert list(idx[1]) == [0, 2]
    assert np.allclose(score[1], [0.5, 0.3])


def test_rank_with_only_negative_ratings_preserves_relative_penalties():
    index = _index()
    assert preferred_genres(index, {0: 1}) == []

    ranked = rank_for_user(index, {0: 1}, None, k=5)
    scores = {idx: score for idx, score, _ in ranked}
    reasons = [reason for _, _, reason in ranked]

    assert scores[2] > scores[1]
    assert all(reason == REASON_POPULAR for reason in reasons)


def test_blend_similar_does_not_penalize_covisited_strong_content_neighbor():
    tfidf = csr_matrix(
        np.array([[1.0, 0.0, 0.0], [0.8, 0.6, 0.0], [0.8, 0.0, 0.6]], dtype=np.float32)
    )
    content_idx = np.array([[1, 2], [0, 2], [0, 1]], dtype=np.int32)
    content_score = np.array([[0.8, 0.8], [0.8, 0.64], [0.8, 0.64]], dtype=np.float32)
    covis_idx = np.array([[2], [-1], [-1]], dtype=np.int32)
    covis_score = np.array([[0.3], [0.0], [0.0]], dtype=np.float32)
    covis_support = np.array([[10], [0], [0]], dtype=np.int16)

    idx, score, kind = blend_similar(
        content_idx, content_score, covis_idx, covis_score, covis_support, tfidf, k=2
    )

    assert list(idx[0]) == [2, 1]
    assert score[0, 0] > 0.8
    assert kind[0, 0] == SIMILAR_BY_CONTENT
