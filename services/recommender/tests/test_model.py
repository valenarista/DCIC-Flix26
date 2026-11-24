from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from app.catalog import CatalogSnapshot, MovieRecord, ReviewRecord
from app.model import RecommenderModel

TINY_GRID = {"n_factors": [2], "reg_all": [0.1], "lr_all": [0.01], "n_epochs": [5]}


def _movie(n: int, title: str, genres, directors, cast, plot, rating, votes) -> MovieRecord:
    return MovieRecord(
        movie_id=f"573a1390f29313caabcd{n:04d}",
        title=title,
        year=2000 + n,
        poster=None,
        genres=genres,
        directors=directors,
        cast=cast,
        plot=plot,
        imdb_rating=rating,
        imdb_votes=votes,
    )


def _review(user: str, n: int, rating: int, day: int = 0) -> ReviewRecord:
    return ReviewRecord(
        user_id=user,
        movie_id=f"573a1390f29313caabcd{n:04d}",
        rating=rating,
        date=datetime(2024, 1, 1, tzinfo=UTC) + timedelta(days=day),
    )


MOVIES = [
    _movie(
        1,
        "Inception",
        ["Sci-Fi", "Action"],
        ["Christopher Nolan"],
        ["Leonardo DiCaprio", "Joseph Gordon-Levitt"],
        "A thief steals secrets through dream sharing technology.",
        8.8,
        2000,
    ),
    _movie(
        2,
        "Interstellar",
        ["Sci-Fi", "Drama"],
        ["Christopher Nolan"],
        ["Matthew McConaughey", "Anne Hathaway"],
        "Astronauts travel through a wormhole in space to save humanity.",
        8.7,
        1800,
    ),
    _movie(
        3,
        "Tenet",
        ["Sci-Fi", "Action"],
        ["Christopher Nolan"],
        ["John David Washington"],
        "An agent manipulates time inversion to prevent global war.",
        7.3,
        900,
    ),
    _movie(
        4,
        "Superbad",
        ["Comedy"],
        ["Greg Mottola"],
        ["Jonah Hill", "Michael Cera"],
        "Two high school friends plan a party before graduation.",
        7.6,
        1000,
    ),
    _movie(
        5,
        "Bad Movie",
        ["Comedy"],
        ["Unknown Director"],
        ["Actor One"],
        "A boring flop with no plot depth.",
        2.5,
        500,
    ),
]


def _sample_catalog() -> CatalogSnapshot:
    reviews = [_review("usr_0001", 1, 5), _review("usr_0001", 5, 1), _review("usr_0002", 4, 4)]
    return CatalogSnapshot(movies=MOVIES, reviews=reviews)


def test_bayesian_prior_ranks_popular_and_handles_cold_user():
    model = RecommenderModel.train(_sample_catalog(), "cur-1")
    cold = model.recommend_for_user("usr_9999", k=5)
    assert cold.fallback is True
    assert cold.items[0].movie_id == MOVIES[0].movie_id
    assert cold.items[-1].movie_id == MOVIES[4].movie_id


def test_user_recs_exclude_seen_and_explain_with_anchor():
    model = RecommenderModel.train(_sample_catalog(), "cur-1")
    recs = model.recommend_for_user("usr_0001", k=3)
    assert recs.fallback is False
    rec_ids = [item.movie_id for item in recs.items]
    assert MOVIES[0].movie_id not in rec_ids
    assert MOVIES[4].movie_id not in rec_ids
    assert any(item.reason == "Porque valoraste alto Inception" for item in recs.items)


def test_similar_movies_explain_shared_director():
    model = RecommenderModel.train(_sample_catalog(), "cur-1")
    items = {item.movie_id: item for item in model.similar_movies(MOVIES[0].movie_id, k=3).items}
    assert MOVIES[1].movie_id in items
    assert MOVIES[2].movie_id in items
    assert items[MOVIES[1].movie_id].reason == "Mismo director: Christopher Nolan"
    assert items[MOVIES[1].movie_id].genres == ["Sci-Fi", "Drama"]
    assert items[MOVIES[1].movie_id].imdb_rating == 8.7


def test_search_matches_tfidf_content():
    model = RecommenderModel.train(_sample_catalog(), "cur-1")
    res = model.search("wormhole space astronauts", k=2)
    assert res.items[0].movie_id == MOVIES[1].movie_id


def test_search_matches_title_and_people_even_with_plot():
    model = RecommenderModel.train(_sample_catalog(), "cur-1")
    assert model.search("Inception", k=2).items[0].movie_id == MOVIES[0].movie_id
    nolan = {item.movie_id for item in model.search("Christopher Nolan", k=5).items}
    assert nolan == {MOVIES[0].movie_id, MOVIES[1].movie_id, MOVIES[2].movie_id}
    assert model.search("John David Washington", k=2).items[0].movie_id == MOVIES[2].movie_id


def test_train_with_enough_ratings_adds_svd_with_cross_validation():
    rng = np.random.default_rng(7)
    reviews = [
        _review(f"usr_{u:04d}", n, int(rng.integers(1, 6)), day=n)
        for u in range(1, 21)
        for n in range(1, 6)
    ]
    model = RecommenderModel.train(
        CatalogSnapshot(movies=MOVIES, reviews=reviews), "cur-svd", svd_grid=TINY_GRID
    )
    assert "svd" in model.info.components
    assert model.info.metrics["svd_n_factors"] == 2.0
    assert model.info.metrics["svd_cv_rmse"] > 0
    assert model.index.svd.item_known.all()


def test_artifact_save_load_round_trip(tmp_path):
    model = RecommenderModel.train(_sample_catalog(), "cur-20261120")
    assert not RecommenderModel.has_artifact(tmp_path, "cur-20261120")
    saved_dir = model.save(tmp_path)
    assert RecommenderModel.has_artifact(tmp_path, "cur-20261120")

    loaded = RecommenderModel.load(saved_dir)
    assert loaded.info.catalog_version == "cur-20261120"
    assert loaded.info.model_version == model.info.model_version
    assert loaded.info.trained_at.tzinfo == UTC
    assert loaded.search("dream sharing", k=1).items[0].movie_id == MOVIES[0].movie_id
    assert loaded.recommend_for_user("usr_0001", 3) == model.recommend_for_user("usr_0001", 3)
    assert loaded.similar_movies(MOVIES[0].movie_id, 3) == model.similar_movies(
        MOVIES[0].movie_id, 3
    )
    assert loaded.user_ratings == model.user_ratings


def test_artifact_from_previous_format_is_not_loaded(tmp_path):
    saved = RecommenderModel.train(_sample_catalog(), "cur-old").save(tmp_path)
    for path in saved.glob("state-*.pkl"):
        path.rename(saved / "state-v2.pkl")
    assert not RecommenderModel.has_artifact(tmp_path, "cur-old")


def test_empty_catalog_and_invalid_version_guards(tmp_path):
    empty = RecommenderModel.train(CatalogSnapshot(movies=[], reviews=[]), "cur-empty")
    loaded = RecommenderModel.load(empty.save(tmp_path))
    assert loaded.search("anything", k=5).items == []
    assert loaded.recommend_for_user("usr_1", k=5).items == []
    for bad_version in ("", ".", "..", "../escape", "a/b", "a\\b"):
        with pytest.raises(ValueError):
            RecommenderModel.artifact_dir(tmp_path, bad_version)
