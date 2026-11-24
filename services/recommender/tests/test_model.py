from datetime import UTC, datetime

import pytest

from app.catalog import CatalogSnapshot, MovieRecord, ReviewRecord
from app.model import RecommenderModel


def _sample_catalog() -> CatalogSnapshot:
    movies = [
        MovieRecord(
            movie_id="573a1390f29313caabcd0001",
            title="Inception",
            year=2010,
            poster=None,
            genres=["Sci-Fi", "Action"],
            directors=["Christopher Nolan"],
            cast=["Leonardo DiCaprio", "Joseph Gordon-Levitt"],
            plot="A thief steals secrets through dream sharing technology.",
            imdb_rating=8.8,
            imdb_votes=2000,
        ),
        MovieRecord(
            movie_id="573a1390f29313caabcd0002",
            title="Interstellar",
            year=2014,
            poster=None,
            genres=["Sci-Fi", "Drama"],
            directors=["Christopher Nolan"],
            cast=["Matthew McConaughey", "Anne Hathaway"],
            plot="Astronauts travel through a wormhole in space to save humanity.",
            imdb_rating=8.7,
            imdb_votes=1800,
        ),
        MovieRecord(
            movie_id="573a1390f29313caabcd0003",
            title="Tenet",
            year=2020,
            poster=None,
            genres=["Sci-Fi", "Action"],
            directors=["Christopher Nolan"],
            cast=["John David Washington"],
            plot="An agent manipulates time inversion to prevent global war.",
            imdb_rating=7.3,
            imdb_votes=900,
        ),
        MovieRecord(
            movie_id="573a1390f29313caabcd0004",
            title="Superbad",
            year=2007,
            poster=None,
            genres=["Comedy"],
            directors=["Greg Mottola"],
            cast=["Jonah Hill", "Michael Cera"],
            plot="Two high school friends plan a party before graduation.",
            imdb_rating=7.6,
            imdb_votes=1000,
        ),
        MovieRecord(
            movie_id="573a1390f29313caabcd0005",
            title="Bad Movie",
            year=2001,
            poster=None,
            genres=["Comedy"],
            directors=["Unknown Director"],
            cast=["Actor One"],
            plot="A boring flop with no plot depth.",
            imdb_rating=2.5,
            imdb_votes=500,
        ),
    ]
    reviews = [
        ReviewRecord(user_id="usr_0001", movie_id="573a1390f29313caabcd0001", rating=5),
        ReviewRecord(user_id="usr_0001", movie_id="573a1390f29313caabcd0005", rating=1),
        ReviewRecord(user_id="usr_0002", movie_id="573a1390f29313caabcd0004", rating=4),
    ]
    return CatalogSnapshot(movies=movies, reviews=reviews)


def test_bayesian_prior_ranks_popular_and_handles_cold_user():
    model = RecommenderModel.train(_sample_catalog(), "cur-1")
    cold = model.recommend_for_user("usr_9999", k=5)
    assert cold.fallback is True
    assert cold.items[0].movie_id == "573a1390f29313caabcd0001"
    assert cold.items[-1].movie_id == "573a1390f29313caabcd0005"


def test_content_similarity_and_user_recs_with_reasons():
    model = RecommenderModel.train(_sample_catalog(), "cur-1")
    sim = model.similar_movies("573a1390f29313caabcd0001", k=3)
    top_ids = [item.movie_id for item in sim.items]
    assert "573a1390f29313caabcd0003" in top_ids
    assert "573a1390f29313caabcd0002" in top_ids

    recs = model.recommend_for_user("usr_0001", k=3)
    assert recs.fallback is False
    rec_ids = [item.movie_id for item in recs.items]
    assert "573a1390f29313caabcd0001" not in rec_ids
    assert "573a1390f29313caabcd0005" not in rec_ids
    assert any(item.reason == "Porque valoraste alto Inception" for item in recs.items)


def test_search_matches_tfidf_content():
    model = RecommenderModel.train(_sample_catalog(), "cur-1")
    res = model.search("wormhole space astronauts", k=2)
    assert res.items[0].movie_id == "573a1390f29313caabcd0002"


def test_artifact_save_load_round_trip(tmp_path):
    model = RecommenderModel.train(_sample_catalog(), "cur-20261120")
    assert not RecommenderModel.has_artifact(tmp_path, "cur-20261120")
    saved_dir = model.save(tmp_path)
    assert RecommenderModel.has_artifact(tmp_path, "cur-20261120")

    loaded = RecommenderModel.load(saved_dir)
    assert loaded.info.catalog_version == "cur-20261120"
    assert loaded.info.model_version == model.info.model_version
    assert isinstance(loaded.info.trained_at, datetime)
    assert loaded.info.trained_at.tzinfo == UTC
    assert loaded.search("dream sharing", k=1).items[0].movie_id == "573a1390f29313caabcd0001"


def test_empty_catalog_and_invalid_version_guards(tmp_path):
    empty = RecommenderModel.train(CatalogSnapshot(movies=[], reviews=[]), "cur-empty")
    saved = empty.save(tmp_path)
    loaded = RecommenderModel.load(saved)
    assert loaded.search("anything", k=5).items == []
    assert loaded.recommend_for_user("usr_1", k=5).items == []
    for bad_version in ("", ".", "..", "../escape", "a/b", "a\\b"):
        with pytest.raises(ValueError):
            RecommenderModel.artifact_dir(tmp_path, bad_version)
