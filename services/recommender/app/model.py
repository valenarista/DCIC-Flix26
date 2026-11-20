from __future__ import annotations

import json
import pickle
import re
import shutil
import time
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
from scipy.sparse import csr_matrix, load_npz, save_npz
from sklearn.feature_extraction.text import TfidfVectorizer

from app.catalog import CatalogSnapshot, MovieRecord
from dcicflix_shared.contracts.recommender import (
    ModelInfoResponse,
    RecommendedItem,
    SearchResponse,
    SimilarMoviesResponse,
    UserRecommendationsResponse,
)

TOP_K_SIMILAR = 50
TOP_K_USER = 50
BLOCK_SIZE = 256
BAYESIAN_SMOOTHING_M = 5.0
IMDB_VOTES_CAP = 200.0
IMDB_VOTE_SCALE = 0.05
TOKEN_RE = re.compile(r"\s+")


@dataclass(slots=True)
class MovieCard:
    movie_id: str
    title: str
    year: int | None
    poster: str | None


def _normalize_token(text: str) -> str:
    return TOKEN_RE.sub("_", text.strip().lower())


def _build_soup(movie: MovieRecord) -> str:
    genres = [_normalize_token(g) for g in movie.genres if g.strip()]
    directors = [_normalize_token(d) for d in movie.directors if d.strip()]
    cast = [_normalize_token(c) for c in movie.cast[:5] if c.strip()]
    tokens = genres * 2 + directors * 2 + cast
    body = movie.plot.strip() if movie.plot and movie.plot.strip() else movie.title
    return f"{' '.join(tokens)} {body}".strip()


def _compute_bayesian_scores(
    movies: list[MovieRecord],
    ratings_by_idx: dict[int, list[int]],
) -> tuple[np.ndarray, list[int]]:
    n_movies = len(movies)
    if n_movies == 0:
        return np.zeros(0, dtype=np.float32), []

    raw_v = np.zeros(n_movies, dtype=np.float64)
    raw_sum = np.zeros(n_movies, dtype=np.float64)

    for idx, movie in enumerate(movies):
        comm_ratings = ratings_by_idx.get(idx, [])
        comm_cnt = float(len(comm_ratings))
        comm_total = float(sum(comm_ratings))

        imdb_eff = 0.0
        imdb_total = 0.0
        if movie.imdb_rating is not None and movie.imdb_votes:
            imdb_eff = min(float(movie.imdb_votes), IMDB_VOTES_CAP) * IMDB_VOTE_SCALE
            imdb_rating_5 = 1.0 + 0.4 * float(movie.imdb_rating)
            imdb_total = imdb_eff * imdb_rating_5

        raw_v[idx] = comm_cnt + imdb_eff
        raw_sum[idx] = comm_total + imdb_total

    has_votes = raw_v > 0
    global_c = float(raw_sum[has_votes].sum() / raw_v[has_votes].sum()) if has_votes.any() else 3.5

    weighted_r = np.where(has_votes, raw_sum / np.maximum(raw_v, 1e-9), global_c)
    wr = (raw_v / (raw_v + BAYESIAN_SMOOTHING_M)) * weighted_r + (
        BAYESIAN_SMOOTHING_M / (raw_v + BAYESIAN_SMOOTHING_M)
    ) * global_c
    bayes_norm = np.clip((wr - 1.0) / 4.0, 0.0, 1.0).astype(np.float32)
    popular_order = [int(i) for i in np.argsort(-bayes_norm, kind="mergesort")]
    return bayes_norm, popular_order


def _compute_tfidf_and_similar(
    soups: list[str],
    top_k: int = TOP_K_SIMILAR,
    block_size: int = BLOCK_SIZE,
) -> tuple[TfidfVectorizer | None, csr_matrix, list[list[tuple[int, float]]]]:
    n_movies = len(soups)
    if n_movies == 0:
        return None, csr_matrix((0, 0), dtype=np.float32), []

    min_df = 2 if n_movies >= 100 else 1
    stop_words = "english" if n_movies >= 100 else None
    vectorizer = TfidfVectorizer(
        ngram_range=(1, 2),
        min_df=min_df,
        max_features=50_000,
        stop_words=stop_words,
        dtype=np.float32,
    )
    try:
        tfidf = vectorizer.fit_transform(soups).tocsr()
    except ValueError:
        return None, csr_matrix((n_movies, 0), dtype=np.float32), [[] for _ in range(n_movies)]

    actual_k = min(top_k, n_movies - 1)
    if actual_k <= 0:
        return vectorizer, tfidf, [[] for _ in range(n_movies)]

    similar_top_k: list[list[tuple[int, float]]] = [[] for _ in range(n_movies)]
    tfidf_t = tfidf.T.tocsr()

    # Similitud coseno por bloques para no materializar la matriz densa N x N.
    for start in range(0, n_movies, block_size):
        end = min(start + block_size, n_movies)
        sims = (tfidf[start:end] @ tfidf_t).toarray()
        for local_i in range(end - start):
            sims[local_i, start + local_i] = -1.0

        candidate_idx = np.argpartition(sims, -actual_k, axis=1)[:, -actual_k:]
        row_idx = np.arange(end - start)[:, None]
        candidate_scores = sims[row_idx, candidate_idx]
        order = np.argsort(-candidate_scores, axis=1)
        sorted_idx = candidate_idx[row_idx, order]
        sorted_scores = candidate_scores[row_idx, order]

        for local_i in range(end - start):
            neighbors: list[tuple[int, float]] = []
            for j, score in zip(sorted_idx[local_i], sorted_scores[local_i], strict=True):
                s = float(score)
                if s > 0.0:
                    neighbors.append((int(j), round(s, 6)))
            similar_top_k[start + local_i] = neighbors

    return vectorizer, tfidf, similar_top_k


def _precompute_user_recommendations(
    user_ratings: dict[str, list[tuple[int, int]]],
    cards: list[MovieCard],
    bayes_norm: np.ndarray,
    popular_order: list[int],
    similar_top_k: list[list[tuple[int, float]]],
    top_k: int = TOP_K_USER,
) -> dict[str, list[tuple[int, float, str]]]:
    user_top_k: dict[str, list[tuple[int, float, str]]] = {}

    for user_id, ratings in user_ratings.items():
        seen = {idx for idx, _ in ratings}
        anchors = [(idx, r) for idx, r in ratings if r >= 4]
        if not anchors:
            anchors = [(idx, r) for idx, r in ratings if r >= 3]
        anchors.sort(key=lambda pair: (pair[1], float(bayes_norm[pair[0]])), reverse=True)

        candidate_scores: dict[int, float] = defaultdict(float)
        best_anchor: dict[int, tuple[float, int]] = {}

        for anchor_idx, rating in anchors:
            weight = float(rating) / 5.0
            for neighbor_idx, sim in similar_top_k[anchor_idx]:
                if neighbor_idx in seen:
                    continue
                contrib = sim * weight
                candidate_scores[neighbor_idx] += contrib
                prev = best_anchor.get(neighbor_idx)
                if prev is None or contrib > prev[0]:
                    best_anchor[neighbor_idx] = (contrib, anchor_idx)

        ranked: list[tuple[int, float, str]] = []
        if candidate_scores:
            max_affinity = max(candidate_scores.values())
            for cand_idx, raw_aff in candidate_scores.items():
                aff_norm = raw_aff / max_affinity if max_affinity > 0 else 0.0
                score = round(0.8 * aff_norm + 0.2 * float(bayes_norm[cand_idx]), 6)
                anchor_title = cards[best_anchor[cand_idx][1]].title
                ranked.append((cand_idx, score, f"Porque valoraste alto {anchor_title}"))
            ranked.sort(key=lambda item: item[1], reverse=True)
            ranked = ranked[:top_k]

        picked = {item[0] for item in ranked}
        if len(ranked) < top_k:
            for pop_idx in popular_order:
                if pop_idx in seen or pop_idx in picked:
                    continue
                ranked.append(
                    (
                        pop_idx,
                        round(float(bayes_norm[pop_idx]), 6),
                        "Popular en el catálogo",
                    )
                )
                picked.add(pop_idx)
                if len(ranked) >= top_k:
                    break

        user_top_k[user_id] = ranked

    return user_top_k


class RecommenderModel:
    """Modelo en memoria para serving < 20 ms: prior bayesiano + contenido TF-IDF."""

    def __init__(
        self,
        *,
        info: ModelInfoResponse,
        cards: list[MovieCard],
        id_to_idx: dict[str, int],
        popular_order: list[int],
        bayes_norm: np.ndarray,
        similar_top_k: list[list[tuple[int, float]]],
        user_top_k: dict[str, list[tuple[int, float, str]]],
        vectorizer: TfidfVectorizer | None,
        tfidf_matrix: csr_matrix,
    ) -> None:
        self.info = info
        self.cards = cards
        self.id_to_idx = id_to_idx
        self.popular_order = popular_order
        self.bayes_norm = bayes_norm
        self.similar_top_k = similar_top_k
        self.user_top_k = user_top_k
        self.vectorizer = vectorizer
        self.tfidf_matrix = tfidf_matrix

    @classmethod
    def train(cls, catalog: CatalogSnapshot, catalog_version: str) -> RecommenderModel:
        t0 = time.perf_counter()
        cards: list[MovieCard] = []
        id_to_idx: dict[str, int] = {}
        soups: list[str] = []

        for idx, movie in enumerate(catalog.movies):
            cards.append(
                MovieCard(
                    movie_id=movie.movie_id,
                    title=movie.title,
                    year=movie.year,
                    poster=movie.poster,
                )
            )
            id_to_idx[movie.movie_id] = idx
            soups.append(_build_soup(movie))

        ratings_by_idx: dict[int, list[int]] = defaultdict(list)
        user_ratings: dict[str, list[tuple[int, int]]] = defaultdict(list)
        for review in catalog.reviews:
            movie_idx = id_to_idx.get(review.movie_id)
            if movie_idx is None:
                continue
            ratings_by_idx[movie_idx].append(review.rating)
            user_ratings[review.user_id].append((movie_idx, review.rating))

        bayes_norm, popular_order = _compute_bayesian_scores(catalog.movies, ratings_by_idx)
        vectorizer, tfidf_matrix, similar_top_k = _compute_tfidf_and_similar(soups)
        user_top_k = _precompute_user_recommendations(
            user_ratings, cards, bayes_norm, popular_order, similar_top_k
        )

        trained_at = datetime.now(UTC)
        train_seconds = round(time.perf_counter() - t0, 4)
        model_version = f"rec-{catalog_version}-{trained_at.strftime('%Y%m%d%H%M%S')}"
        info = ModelInfoResponse(
            model_version=model_version,
            catalog_version=catalog_version,
            trained_at=trained_at,
            components=["bayesian_popularity", "tfidf_content"],
            catalog_size=len(cards),
            user_count=len(user_top_k),
            metrics={
                "vocab_size": float(tfidf_matrix.shape[1]),
                "train_seconds": train_seconds,
            },
        )
        return cls(
            info=info,
            cards=cards,
            id_to_idx=id_to_idx,
            popular_order=popular_order,
            bayes_norm=bayes_norm,
            similar_top_k=similar_top_k,
            user_top_k=user_top_k,
            vectorizer=vectorizer,
            tfidf_matrix=tfidf_matrix,
        )

    def _to_item(self, idx: int, score: float, reason: str | None) -> RecommendedItem:
        card = self.cards[idx]
        return RecommendedItem(
            movie_id=card.movie_id,
            title=card.title,
            year=card.year,
            poster=card.poster,
            score=score,
            reason=reason,
        )

    def recommend_for_user(self, user_id: str, k: int) -> UserRecommendationsResponse:
        precomputed = self.user_top_k.get(user_id)
        if precomputed is not None:
            items = [self._to_item(idx, score, reason) for idx, score, reason in precomputed[:k]]
            return UserRecommendationsResponse(
                user_id=user_id,
                model_version=self.info.model_version,
                fallback=False,
                items=items,
            )

        items = [
            self._to_item(
                idx,
                round(float(self.bayes_norm[idx]), 6),
                "Popular en el catálogo",
            )
            for idx in self.popular_order[:k]
        ]
        return UserRecommendationsResponse(
            user_id=user_id,
            model_version=self.info.model_version,
            fallback=True,
            items=items,
        )

    def similar_movies(self, movie_id: str, k: int) -> SimilarMoviesResponse:
        idx = self.id_to_idx.get(movie_id)
        if idx is None:
            raise KeyError(movie_id)
        items = [
            self._to_item(neighbor_idx, score, "Similitud de contenido")
            for neighbor_idx, score in self.similar_top_k[idx][:k]
        ]
        return SimilarMoviesResponse(
            movie_id=movie_id,
            model_version=self.info.model_version,
            items=items,
        )

    def search(self, query: str, k: int) -> SearchResponse:
        if self.vectorizer is None or self.tfidf_matrix.shape[0] == 0:
            return SearchResponse(
                query=query,
                model_version=self.info.model_version,
                items=[],
            )
        q_vec = self.vectorizer.transform([query])
        sims = (self.tfidf_matrix @ q_vec.T).toarray().ravel()
        matched_idx = np.flatnonzero(sims > 0.0)
        if matched_idx.size == 0:
            return SearchResponse(
                query=query,
                model_version=self.info.model_version,
                items=[],
            )
        blended = 0.85 * sims[matched_idx] + 0.15 * self.bayes_norm[matched_idx]
        order = np.argsort(-blended, kind="mergesort")[:k]
        items = [
            self._to_item(
                int(matched_idx[pos]),
                round(float(blended[pos]), 6),
                "Coincidencia de contenido",
            )
            for pos in order
        ]
        return SearchResponse(
            query=query,
            model_version=self.info.model_version,
            items=items,
        )

    @staticmethod
    def artifact_dir(models_dir: Path, catalog_version: str) -> Path:
        safe_version = Path(catalog_version).name
        if (
            not catalog_version
            or safe_version != catalog_version
            or safe_version in {".", ".."}
            or "/" in catalog_version
            or "\\" in catalog_version
        ):
            raise ValueError(f"Invalid catalog_version: {catalog_version!r}")
        return models_dir / safe_version

    @classmethod
    def has_artifact(cls, models_dir: Path, catalog_version: str) -> bool:
        target = cls.artifact_dir(models_dir, catalog_version)
        meta_path = target / "meta.json"
        if not (
            meta_path.is_file()
            and (target / "state.pkl").is_file()
            and (target / "tfidf.npz").is_file()
        ):
            return False
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            return meta.get("catalog_version") == catalog_version
        except (OSError, ValueError):
            return False

    def save(self, models_dir: Path) -> Path:
        models_dir.mkdir(parents=True, exist_ok=True)
        target = self.artifact_dir(models_dir, self.info.catalog_version)
        tmp_dir = models_dir / f".tmp-{target.name}-{int(time.time() * 1000)}"
        if tmp_dir.exists():
            shutil.rmtree(tmp_dir)
        tmp_dir.mkdir(parents=True, exist_ok=True)

        try:
            state = {
                "cards": self.cards,
                "id_to_idx": self.id_to_idx,
                "popular_order": self.popular_order,
                "bayes_norm": self.bayes_norm,
                "similar_top_k": self.similar_top_k,
                "user_top_k": self.user_top_k,
                "vectorizer": self.vectorizer,
            }
            with (tmp_dir / "state.pkl").open("wb") as f:
                pickle.dump(state, f, protocol=pickle.HIGHEST_PROTOCOL)
            save_npz(tmp_dir / "tfidf.npz", self.tfidf_matrix, compressed=False)
            (tmp_dir / "meta.json").write_text(self.info.model_dump_json(), encoding="utf-8")

            if target.exists():
                backup = models_dir / f".old-{target.name}-{int(time.time() * 1000)}"
                target.replace(backup)
                tmp_dir.replace(target)
                shutil.rmtree(backup, ignore_errors=True)
            else:
                tmp_dir.replace(target)
        except Exception:
            shutil.rmtree(tmp_dir, ignore_errors=True)
            raise

        return target

    @classmethod
    def load(cls, artifact_path: Path) -> RecommenderModel:
        info = ModelInfoResponse.model_validate_json(
            (artifact_path / "meta.json").read_text(encoding="utf-8")
        )
        with (artifact_path / "state.pkl").open("rb") as f:
            state = pickle.load(f)
        tfidf_matrix = load_npz(artifact_path / "tfidf.npz").tocsr()
        return cls(
            info=info,
            cards=state["cards"],
            id_to_idx=state["id_to_idx"],
            popular_order=state["popular_order"],
            bayes_norm=state["bayes_norm"],
            similar_top_k=state["similar_top_k"],
            user_top_k=state["user_top_k"],
            vectorizer=state["vectorizer"],
            tfidf_matrix=tfidf_matrix,
        )


def train_and_save_artifact(
    catalog: CatalogSnapshot,
    catalog_version: str,
    models_dir: str,
) -> str:
    """Punto de entrada picklable para entrenar en un proceso separado (sin GIL)."""
    model = RecommenderModel.train(catalog, catalog_version)
    saved_dir = model.save(Path(models_dir))
    return str(saved_dir)
