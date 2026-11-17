import numpy as np

from app.collaborative import RatingRow, covisitation, train_svd

TINY_GRID = {"n_factors": [3], "reg_all": [0.05], "lr_all": [0.01], "n_epochs": [60]}


def _two_taste_groups() -> list[RatingRow]:
    """Usuarios pares aman los ítems 0-4 y odian 5-9; los impares, al revés."""
    rows = []
    for u in range(30):
        for item in range(10):
            likes_first = u % 2 == 0
            liked = (item < 5) == likes_first
            rows.append(RatingRow(f"usr_{u:04d}", item, 5 if liked else 1, imputed=False))
    return rows


def test_fold_in_reproduces_the_trained_user_taste():
    rows = _two_taste_groups()
    svd = train_svd(rows, n_items=10, param_grid=TINY_GRID)
    trained = svd.predict_all(*svd.user_params("usr_0000"))

    ratings = {r.item_idx: r.rating for r in rows if r.user_id == "usr_0000"}
    folded = svd.predict_all(*svd.fold_in(ratings))

    assert np.corrcoef(trained, folded)[0, 1] > 0.95
    assert folded[:5].mean() > folded[5:].mean() + 1.0


def test_fold_in_with_a_single_vote_stays_regularized():
    svd = train_svd(_two_taste_groups(), n_items=10, param_grid=TINY_GRID)
    bias, vector = svd.fold_in({0: 5})
    assert abs(bias) < 2.0
    assert np.linalg.norm(vector) < 2.0


def test_unknown_items_predict_the_user_baseline():
    svd = train_svd(_two_taste_groups(), n_items=12, param_grid=TINY_GRID)
    bias, vector = svd.user_params("usr_0001")
    predictions = svd.predict_all(bias, vector)
    assert not svd.item_known[10:].any()
    assert np.allclose(predictions[10:], svd.global_mean + bias)
    assert svd.fold_in({10: 5, 11: 4}) is None


def test_imputed_ratings_pull_less_than_original_ones():
    base = [RatingRow(f"usr_{u:04d}", u % 3, 3, imputed=False) for u in range(60)]
    original = train_svd([*base, RatingRow("usr_0100", 3, 5, imputed=False)], 4, TINY_GRID)
    imputed = train_svd([*base, RatingRow("usr_0100", 3, 5, imputed=True)], 4, TINY_GRID)
    assert imputed.item_bias[3] < original.item_bias[3]


def test_too_few_ratings_skip_cross_validation_and_no_ratings_skip_svd():
    few = [RatingRow("usr_0001", 0, 4, False), RatingRow("usr_0002", 1, 2, False)]
    svd = train_svd(few, n_items=2, param_grid=TINY_GRID)
    assert svd.cv_rmse is None
    assert svd.params["n_factors"] == 3.0
    assert train_svd([], n_items=2) is None


def test_covisitation_requires_minimum_support_of_high_ratings():
    user_ratings = {
        "usr_0001": {0: 5, 1: 4},
        "usr_0002": {0: 4, 1: 5},
        "usr_0003": {0: 5, 1: 5, 2: 5},
        "usr_0004": {0: 5, 3: 2},
        "usr_0005": {0: 3, 3: 3},
    }
    idx, score, support = covisitation(user_ratings, n_items=4, k=3)

    assert idx[0, 0] == 1
    assert support[0, 0] == 3
    assert score[0, 0] > 0
    assert 2 not in idx[0]
    assert 3 not in idx[0]
    assert (idx[3] == -1).all()
