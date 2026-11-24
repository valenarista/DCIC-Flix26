from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from app.catalog import CatalogSnapshot, MovieRecord, ReviewRecord
from app.eval import STRATEGIES, evaluate, format_markdown, svd_strategy, temporal_split
from app.model import RecommenderModel

TINY_GRID = {"n_factors": [2], "reg_all": [0.1], "lr_all": [0.01], "n_epochs": [5]}
GENRES = ["Drama", "Comedy", "Horror"]


def _catalog(n_movies: int = 30, n_users: int = 12, per_user: int = 10) -> CatalogSnapshot:
    rng = np.random.default_rng(3)
    movies = [
        MovieRecord(
            movie_id=f"573a1390f29313caabcd{n:04d}",
            title=f"Movie {n}",
            year=1990 + n,
            poster=None,
            genres=[GENRES[n % 3]],
            directors=[f"Director {n % 5}"],
            cast=[f"Actor {n % 7}"],
            plot=f"A {GENRES[n % 3].lower()} story number {n} about people.",
            imdb_rating=float(rng.uniform(4, 9)),
            imdb_votes=int(rng.integers(100, 2000)),
        )
        for n in range(n_movies)
    ]
    start = datetime(2024, 1, 1, tzinfo=UTC)
    reviews = [
        ReviewRecord(
            user_id=f"usr_{u:04d}",
            movie_id=movies[int(n)].movie_id,
            rating=int(rng.integers(2, 6)),
            date=start + timedelta(days=int(day)),
        )
        for u in range(n_users)
        for day, n in enumerate(rng.choice(n_movies, per_user, replace=False))
    ]
    return CatalogSnapshot(movies=movies, reviews=reviews)


def test_temporal_split_holds_out_the_latest_fifth_of_each_user():
    catalog = _catalog()
    train, test = temporal_split(catalog)

    assert len(train.reviews) + sum(len(v) for v in test.values()) == len(catalog.reviews)
    for user_id, held_out in test.items():
        kept = [r for r in train.reviews if r.user_id == user_id]
        assert len(held_out) == 2
        assert max(r.date for r in kept) < min(r.date for r in held_out)


def test_temporal_split_keeps_a_single_review_user_in_train():
    catalog = _catalog()
    lone = ReviewRecord("usr_0999", catalog.movies[0].movie_id, 5, datetime(2024, 1, 1, tzinfo=UTC))
    train, test = temporal_split(CatalogSnapshot(catalog.movies, [*catalog.reviews, lone]))
    assert "usr_0999" not in test
    assert lone in train.reviews


def test_evaluate_reports_every_strategy_and_rating_errors():
    report = evaluate(_catalog(), k=5, svd_grid=TINY_GRID)

    assert set(report["ranking"]) == set(STRATEGIES)
    for metrics in report["ranking"].values():
        assert all(0.0 <= value <= 1.0 for value in metrics.values())
    assert report["evaluated_users"] > 0
    assert report["rating"]["svd"]["rmse"] > 0

    table = format_markdown(report)
    assert "| híbrido |" in table
    assert "Precision@5" in table


def test_svd_strategy_never_recommends_seen_items():
    catalog = _catalog(n_movies=6, n_users=6, per_user=4)
    model = RecommenderModel.train(catalog, "eval-seen", svd_grid=TINY_GRID)
    seen = np.zeros(len(model.cards), dtype=bool)
    seen[list(model.user_ratings["usr_0000"])] = True

    ranked = svd_strategy(model, "usr_0000", seen, k=10)
    assert len(ranked) == 2
    assert all(not seen[idx] for idx in ranked)


def test_evaluate_without_relevant_items_returns_zeros_and_validates_k():
    catalog = _catalog(n_movies=10, n_users=4, per_user=4)
    low = CatalogSnapshot(
        movies=catalog.movies,
        reviews=[ReviewRecord(r.user_id, r.movie_id, 2, r.date) for r in catalog.reviews],
    )
    report = evaluate(low, k=5, svd_grid=TINY_GRID)
    assert report["evaluated_users"] == 0
    for metrics in report["ranking"].values():
        assert all(value == 0.0 for value in metrics.values())

    with pytest.raises(ValueError):
        evaluate(low, k=0, svd_grid=TINY_GRID)
