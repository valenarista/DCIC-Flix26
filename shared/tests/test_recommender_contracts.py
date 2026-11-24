import pytest
from pydantic import ValidationError

from dcicflix_shared.contracts.recommender import (
    ModelInfoResponse,
    RecommendedItem,
    SearchResponse,
    SimilarMoviesResponse,
    UserRecommendationsResponse,
)

ITEM = {
    "movie_id": "573a1390f29313caabcd4135",
    "title": "The Great Train Robbery",
    "year": 1903,
    "poster": None,
    "score": 0.91,
    "reason": "Porque valoraste alto Heat",
}


def test_recommended_item_round_trip():
    item = RecommendedItem.model_validate(ITEM)
    assert item.movie_id == ITEM["movie_id"]
    assert item.score == pytest.approx(0.91)
    assert item.genres == []
    assert item.imdb_rating is None


def test_recommended_item_carries_card_metadata():
    item = RecommendedItem.model_validate({**ITEM, "genres": ["Western"], "imdb_rating": 7.4})
    assert item.genres == ["Western"]
    assert item.imdb_rating == pytest.approx(7.4)


@pytest.mark.parametrize("field", ["movie_id", "title"])
def test_recommended_item_rejects_empty_required_strings(field):
    with pytest.raises(ValidationError):
        RecommendedItem.model_validate({**ITEM, field: ""})


def test_user_recommendations_response_defaults_and_items():
    resp = UserRecommendationsResponse.model_validate(
        {
            "user_id": "usr_0042",
            "model_version": "rec-20261120-1810",
            "items": [ITEM],
        }
    )
    assert not resp.fallback
    assert len(resp.items) == 1


def test_similar_and_search_responses():
    similar = SimilarMoviesResponse.model_validate(
        {
            "movie_id": ITEM["movie_id"],
            "model_version": "rec-20261120-1810",
            "items": [ITEM],
        }
    )
    search = SearchResponse.model_validate(
        {
            "query": "train heist",
            "model_version": "rec-20261120-1810",
            "items": [ITEM],
        }
    )
    assert similar.items[0].title == ITEM["title"]
    assert search.query == "train heist"


def test_model_info_response_validates_counts():
    info = ModelInfoResponse.model_validate(
        {
            "model_version": "rec-20261120-1810",
            "catalog_version": "cur-20261120-1800",
            "trained_at": "2026-11-20T18:12:00Z",
            "components": ["bayesian_popularity", "tfidf_content"],
            "catalog_size": 19145,
            "user_count": 2000,
            "metrics": {"tfidf_vocab": 50000.0},
        }
    )
    assert info.catalog_size == 19145
    with pytest.raises(ValidationError):
        ModelInfoResponse.model_validate(
            {
                "model_version": "rec-1",
                "catalog_version": "cur-1",
                "trained_at": "2026-11-20T18:12:00Z",
                "catalog_size": -1,
            }
        )
