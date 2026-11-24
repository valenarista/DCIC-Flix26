from dataclasses import dataclass

import numpy as np
from scipy.sparse import csr_matrix, diags
from surprise import SVD, Dataset, Reader
from surprise.dataset import DatasetAutoFolds
from surprise.model_selection import GridSearchCV, KFold

# Grilla chica alrededor del óptimo de una búsqueda de 64 combinaciones sobre el seed
# (RMSE CV 0,78 vs. 0,89 de predecir la media): con 0,15 % de densidad gana regularizar
# fuerte con pocos factores.
SVD_PARAM_GRID: dict[str, list[float]] = {
    "n_factors": [10, 20],
    "reg_all": [0.1, 0.2],
    "lr_all": [0.01],
    "n_epochs": [40],
}
CV_FOLDS = 3
MIN_RATINGS_FOR_CV = 50
RANDOM_STATE = 42
IMPUTED_RATING_WEIGHT = 0.5
FOLD_IN_PRIOR = 1.0

COVIS_MIN_RATING = 4
COVIS_MIN_SUPPORT = 2
COVIS_SHRINK = 5.0
TOP_K_COVIS = 20


@dataclass(slots=True)
class RatingRow:
    user_id: str
    item_idx: int
    rating: int
    imputed: bool


class _InMemoryDataset(DatasetAutoFolds):
    """surprise solo arma datasets desde un archivo o un DataFrame; construirlo desde
    tuplas evita sumar pandas como dependencia."""

    def __init__(self, raw_ratings: list[tuple[str, int, float, None]]) -> None:
        Dataset.__init__(self, Reader(rating_scale=(1, 5)))
        self.raw_ratings = raw_ratings
        self.has_been_split = False


@dataclass(slots=True)
class SvdFactors:
    """Factores de SVD alineados al índice del catálogo, para servir sin surprise.

    Una película sin ratings queda con sesgo y factores en cero: su predicción es
    μ + b_u, lo mismo que devuelve surprise para un ítem desconocido."""

    global_mean: float
    user_index: dict[str, int]
    user_factors: np.ndarray
    user_bias: np.ndarray
    item_factors: np.ndarray
    item_bias: np.ndarray
    item_known: np.ndarray
    reg: float
    params: dict[str, float]
    cv_rmse: float | None

    def user_params(self, user_id: str) -> tuple[float, np.ndarray] | None:
        row = self.user_index.get(user_id)
        if row is None:
            return None
        return float(self.user_bias[row]), self.user_factors[row]

    def predict_all(self, user_bias: float, user_vec: np.ndarray) -> np.ndarray:
        return self.global_mean + user_bias + self.item_bias + self.item_factors @ user_vec

    def fold_in(self, ratings: dict[int, int]) -> tuple[float, np.ndarray] | None:
        """Ajusta (b_u, p_u) de un usuario con los ítems fijos: ridge en forma cerrada.

        SGD regulariza en cada rating, así que el λ equivalente crece con n; el piso
        FOLD_IN_PRIOR evita que un usuario con un solo voto quede sobreajustado."""
        items = [idx for idx in ratings if self.item_known[idx]]
        if not items:
            return None
        idx = np.asarray(items, dtype=np.int64)
        target = (
            np.asarray([ratings[i] for i in items], dtype=np.float64)
            - self.global_mean
            - self.item_bias[idx]
        )
        design = np.hstack([np.ones((idx.size, 1)), self.item_factors[idx].astype(np.float64)])
        lam = self.reg * idx.size + FOLD_IN_PRIOR
        gram = design.T @ design + lam * np.eye(design.shape[1])
        solution = np.linalg.solve(gram, design.T @ target)
        return float(solution[0]), solution[1:].astype(np.float32)


def train_svd(
    rows: list[RatingRow],
    n_items: int,
    param_grid: dict[str, list[float]] | None = None,
) -> SvdFactors | None:
    if not rows:
        return None
    grid = param_grid or SVD_PARAM_GRID
    global_mean = float(np.mean([row.rating for row in rows if not row.imputed] or [3.0]))
    # SVD de surprise no acepta pesos por muestra: un rating imputado por el LLM entra
    # encogido hacia la media, así su error (y su tirón en el gradiente) es menor.
    raw = [
        (
            row.user_id,
            row.item_idx,
            global_mean + IMPUTED_RATING_WEIGHT * (row.rating - global_mean)
            if row.imputed
            else float(row.rating),
            None,
        )
        for row in rows
    ]
    data = _InMemoryDataset(raw)

    params = {name: values[0] for name, values in grid.items()}
    cv_rmse: float | None = None
    if len(raw) >= MIN_RATINGS_FOR_CV:
        search = GridSearchCV(
            SVD,
            {**grid, "random_state": [RANDOM_STATE]},
            measures=["rmse"],
            cv=KFold(n_splits=CV_FOLDS, random_state=RANDOM_STATE, shuffle=True),
            n_jobs=1,
        )
        search.fit(data)
        params = {k: v for k, v in search.best_params["rmse"].items() if k != "random_state"}
        cv_rmse = float(search.best_score["rmse"])

    trainset = data.build_full_trainset()
    algo = SVD(**params, random_state=RANDOM_STATE)
    algo.fit(trainset)

    n_factors = int(params["n_factors"])
    item_factors = np.zeros((n_items, n_factors), dtype=np.float32)
    item_bias = np.zeros(n_items, dtype=np.float32)
    item_known = np.zeros(n_items, dtype=bool)
    for inner_iid in trainset.all_items():
        idx = int(trainset.to_raw_iid(inner_iid))
        item_factors[idx] = algo.qi[inner_iid]
        item_bias[idx] = algo.bi[inner_iid]
        item_known[idx] = True

    user_index = {str(trainset.to_raw_uid(u)): u for u in trainset.all_users()}
    return SvdFactors(
        global_mean=float(trainset.global_mean),
        user_index=user_index,
        user_factors=algo.pu.astype(np.float32),
        user_bias=algo.bu.astype(np.float32),
        item_factors=item_factors,
        item_bias=item_bias,
        item_known=item_known,
        reg=float(params["reg_all"]),
        params={k: float(v) for k, v in params.items()},
        cv_rmse=cv_rmse,
    )


def covisitation(
    user_ratings: dict[str, dict[int, int]], n_items: int, k: int = TOP_K_COVIS
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Similitud ítem-ítem entre películas valoradas alto por los mismos usuarios.

    Coseno sobre la matriz binaria de "le gustó", con shrinkage por soporte y solo para
    pares con al menos COVIS_MIN_SUPPORT usuarios en común. Devuelve (idx, score,
    soporte) como arrays (N, k) rellenos con -1."""
    neighbor_idx = np.full((n_items, k), -1, dtype=np.int32)
    neighbor_score = np.zeros((n_items, k), dtype=np.float32)
    neighbor_support = np.zeros((n_items, k), dtype=np.int16)

    rows: list[int] = []
    cols: list[int] = []
    for user_row, ratings in enumerate(user_ratings.values()):
        for idx, rating in ratings.items():
            if rating >= COVIS_MIN_RATING:
                rows.append(user_row)
                cols.append(idx)
    if not rows or n_items == 0:
        return neighbor_idx, neighbor_score, neighbor_support

    liked = csr_matrix(
        (np.ones(len(rows), dtype=np.float32), (rows, cols)),
        shape=(len(user_ratings), n_items),
    )
    item_counts = np.asarray(liked.sum(axis=0)).ravel()
    co = (liked.T @ liked).tocsr()
    co = (co - diags(co.diagonal(), format="csr")).tocsr()
    co.data[co.data < COVIS_MIN_SUPPORT] = 0
    co.eliminate_zeros()

    for item in np.flatnonzero(np.diff(co.indptr)):
        start, end = co.indptr[item], co.indptr[item + 1]
        others = co.indices[start:end]
        support = co.data[start:end]
        cosine = support / np.sqrt(item_counts[item] * item_counts[others])
        score = cosine * support / (support + COVIS_SHRINK)
        top = np.argsort(-score, kind="mergesort")[:k]
        neighbor_idx[item, : top.size] = others[top]
        neighbor_score[item, : top.size] = score[top]
        neighbor_support[item, : top.size] = support[top]
    return neighbor_idx, neighbor_score, neighbor_support
