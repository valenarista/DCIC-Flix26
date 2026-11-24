from __future__ import annotations

import json
import pickle
import shutil
import time
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
from scipy.sparse import load_npz, save_npz
from sklearn.feature_extraction.text import TfidfVectorizer

from app.catalog import ANONYMOUS_USER_IDS, CatalogSnapshot
from app.collaborative import RatingRow, covisitation, train_svd
from app.content import build_soup, expand_search_query, fit_tfidf, top_k_neighbors
from app.hybrid import SIMILAR_BY_COVIS, HybridIndex, blend_similar, rank_for_user
from app.popularity import bayesian_prior, popular_by_genre
from dcicflix_shared.contracts.recommender import (
    ModelInfoResponse,
    RecommendedItem,
    SearchResponse,
    SimilarMoviesResponse,
    UserRecommendationsResponse,
)

# El nombre del archivo versiona el formato: un artefacto de una versión anterior del
# código no se encuentra y se reentrena, en lugar de fallar al deserializarlo.
STATE_FILE = "state-v3.pkl"
TFIDF_FILE = "tfidf.npz"
META_FILE = "meta.json"
CARD_CAST = 5

REASON_POPULAR = "Popular en el catálogo"
REASON_COVIS = "La valoraron alto los mismos usuarios"
REASON_SIMILAR_CONTENT = "Trama y géneros parecidos"
REASON_SEARCH = "Coincidencia de contenido"


@dataclass(slots=True)
class MovieCard:
    movie_id: str
    title: str
    year: int | None
    poster: str | None
    genres: list[str]
    directors: list[str]
    cast: list[str]
    imdb_rating: float | None


class RecommenderModel:
    """Híbrido precomputado (PLAN.md §7): un request es un lookup en memoria."""

    def __init__(
        self,
        *,
        info: ModelInfoResponse,
        cards: list[MovieCard],
        id_to_idx: dict[str, int],
        index: HybridIndex,
        similar_idx: np.ndarray,
        similar_score: np.ndarray,
        similar_kind: np.ndarray,
        user_ratings: dict[str, dict[int, int]],
        user_top_k: dict[str, list[tuple[int, float, str]]],
        vectorizer: TfidfVectorizer | None,
    ) -> None:
        self.info = info
        self.cards = cards
        self.id_to_idx = id_to_idx
        self.index = index
        self.similar_idx = similar_idx
        self.similar_score = similar_score
        self.similar_kind = similar_kind
        self.user_ratings = user_ratings
        self.user_top_k = user_top_k
        self.vectorizer = vectorizer

    @classmethod
    def train(
        cls,
        catalog: CatalogSnapshot,
        catalog_version: str,
        *,
        svd_grid: dict[str, list[float]] | None = None,
    ) -> RecommenderModel:
        t0 = time.perf_counter()
        cards = [
            MovieCard(
                movie_id=m.movie_id,
                title=m.title,
                year=m.year,
                poster=m.poster,
                genres=list(m.genres),
                directors=list(m.directors),
                cast=list(m.cast[:CARD_CAST]),
                imdb_rating=m.imdb_rating,
            )
            for m in catalog.movies
        ]
        id_to_idx = {card.movie_id: idx for idx, card in enumerate(cards)}

        ratings_by_idx: dict[int, list[int]] = defaultdict(list)
        user_ratings: dict[str, dict[int, int]] = defaultdict(dict)
        rows: list[RatingRow] = []
        for review in catalog.reviews:
            idx = id_to_idx.get(review.movie_id)
            if idx is None:
                continue
            ratings_by_idx[idx].append(review.rating)
            user_ratings[review.user_id][idx] = review.rating
            rows.append(RatingRow(review.user_id, idx, review.rating, review.imputed))

        prior, popular_order = bayesian_prior(catalog.movies, ratings_by_idx)
        vectorizer, tfidf = fit_tfidf([build_soup(m) for m in catalog.movies])
        content_idx, content_score = top_k_neighbors(tfidf)
        svd = train_svd(rows, len(cards), svd_grid)
        covis_idx, covis_score, covis_support = covisitation(user_ratings, len(cards))
        similar_idx, similar_score, similar_kind = blend_similar(
            content_idx, content_score, covis_idx, covis_score, covis_support, tfidf
        )
        index = HybridIndex(
            titles=[card.title for card in cards],
            genres=[card.genres for card in cards],
            prior=prior,
            popular_order=popular_order,
            genre_popular=popular_by_genre(catalog.movies, popular_order),
            content_idx=content_idx,
            content_score=content_score,
            tfidf=tfidf,
            svd=svd,
        )
        user_top_k = {
            user_id: rank_for_user(index, ratings, svd.user_params(user_id) if svd else None)
            for user_id, ratings in user_ratings.items()
        }

        components = ["bayesian_popularity", "tfidf_content", "covisitation", "hybrid_mmr"]
        metrics = {
            "vocab_size": float(tfidf.shape[1]),
            "rated_movies": float(len(ratings_by_idx)),
            "covis_movies": float((covis_idx[:, 0] >= 0).sum()) if len(cards) else 0.0,
        }
        if svd is not None:
            components.insert(2, "svd")
            metrics.update({f"svd_{name}": value for name, value in svd.params.items()})
            if svd.cv_rmse is not None:
                metrics["svd_cv_rmse"] = round(svd.cv_rmse, 4)

        trained_at = datetime.now(UTC)
        metrics["train_seconds"] = round(time.perf_counter() - t0, 4)
        info = ModelInfoResponse(
            model_version=f"rec-{catalog_version}-{trained_at.strftime('%Y%m%d%H%M%S')}",
            catalog_version=catalog_version,
            trained_at=trained_at,
            components=components,
            catalog_size=len(cards),
            user_count=len(user_top_k),
            metrics=metrics,
        )
        return cls(
            info=info,
            cards=cards,
            id_to_idx=id_to_idx,
            index=index,
            similar_idx=similar_idx,
            similar_score=similar_score,
            similar_kind=similar_kind,
            user_ratings=dict(user_ratings),
            user_top_k=user_top_k,
            vectorizer=vectorizer,
        )

    def _to_item(self, idx: int, score: float, reason: str | None) -> RecommendedItem:
        card = self.cards[idx]
        return RecommendedItem(
            movie_id=card.movie_id,
            title=card.title,
            year=card.year,
            poster=card.poster,
            genres=card.genres,
            imdb_rating=card.imdb_rating,
            score=score,
            reason=reason,
        )

    def recommend_for_user(self, user_id: str, k: int) -> UserRecommendationsResponse:
        precomputed = self.user_top_k.get(user_id)
        if precomputed is not None:
            return UserRecommendationsResponse(
                user_id=user_id,
                model_version=self.info.model_version,
                fallback=False,
                items=[self._to_item(idx, score, reason) for idx, score, reason in precomputed[:k]],
            )
        items = [
            self._to_item(int(idx), round(float(self.index.prior[idx]), 6), REASON_POPULAR)
            for idx in self.index.popular_order[:k]
        ]
        return UserRecommendationsResponse(
            user_id=user_id,
            model_version=self.info.model_version,
            fallback=True,
            items=items,
        )

    def apply_interaction(self, user_id: str, movie_id: str, rating: int) -> bool:
        """Fold-in (PLAN.md §7.5): rehace el perfil SVD y el top-50 de un solo usuario
        sin tocar los factores de las películas. Bloquea unos milisegundos: se llama
        desde un hilo, nunca dentro de un request."""
        user_id = user_id.strip()
        if user_id in ANONYMOUS_USER_IDS:
            return False
        idx = self.id_to_idx.get(movie_id)
        if idx is None:
            return False
        ratings = {**self.user_ratings.get(user_id, {}), idx: rating}
        svd = self.index.svd
        params = svd.fold_in(ratings) if svd is not None else None
        self.user_top_k[user_id] = rank_for_user(self.index, ratings, params)
        self.user_ratings[user_id] = ratings
        return True

    def _similar_reason(self, source: int, target: int, kind: int) -> str:
        if kind == SIMILAR_BY_COVIS:
            return REASON_COVIS
        a, b = self.cards[source], self.cards[target]
        director = next((d for d in b.directors if d in a.directors), None)
        if director:
            return f"Mismo director: {director}"
        actor = next((c for c in b.cast if c in a.cast), None)
        if actor:
            return f"Con {actor}"
        return REASON_SIMILAR_CONTENT

    def similar_movies(self, movie_id: str, k: int) -> SimilarMoviesResponse:
        idx = self.id_to_idx.get(movie_id)
        if idx is None:
            raise KeyError(movie_id)
        items: list[RecommendedItem] = []
        for target, score, kind in zip(
            self.similar_idx[idx], self.similar_score[idx], self.similar_kind[idx], strict=True
        ):
            if target < 0 or len(items) == k:
                break
            target = int(target)
            items.append(
                self._to_item(
                    target, round(float(score), 6), self._similar_reason(idx, target, kind)
                )
            )
        return SimilarMoviesResponse(
            movie_id=movie_id, model_version=self.info.model_version, items=items
        )

    def search(self, query: str, k: int) -> SearchResponse:
        tfidf = self.index.tfidf
        if self.vectorizer is None or tfidf.shape[0] == 0:
            return SearchResponse(query=query, model_version=self.info.model_version, items=[])
        sims = (tfidf @ self.vectorizer.transform([expand_search_query(query)]).T).toarray().ravel()
        matched = np.flatnonzero(sims > 0.0)
        blended = 0.85 * sims[matched] + 0.15 * self.index.prior[matched]
        order = np.argsort(-blended, kind="mergesort")[:k]
        items = [
            self._to_item(int(matched[pos]), round(float(blended[pos]), 6), REASON_SEARCH)
            for pos in order
        ]
        return SearchResponse(query=query, model_version=self.info.model_version, items=items)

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
        meta_path = target / META_FILE
        if not (
            meta_path.is_file()
            and (target / STATE_FILE).is_file()
            and (target / TFIDF_FILE).is_file()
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
            index = self.index
            state = {
                "cards": self.cards,
                "id_to_idx": self.id_to_idx,
                "prior": index.prior,
                "popular_order": index.popular_order,
                "genre_popular": index.genre_popular,
                "content_idx": index.content_idx,
                "content_score": index.content_score,
                "svd": index.svd,
                "similar_idx": self.similar_idx,
                "similar_score": self.similar_score,
                "similar_kind": self.similar_kind,
                "user_ratings": self.user_ratings,
                "user_top_k": self.user_top_k,
                "vectorizer": self.vectorizer,
            }
            with (tmp_dir / STATE_FILE).open("wb") as f:
                pickle.dump(state, f, protocol=pickle.HIGHEST_PROTOCOL)
            save_npz(tmp_dir / TFIDF_FILE, index.tfidf, compressed=False)
            (tmp_dir / META_FILE).write_text(self.info.model_dump_json(), encoding="utf-8")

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
            (artifact_path / META_FILE).read_text(encoding="utf-8")
        )
        with (artifact_path / STATE_FILE).open("rb") as f:
            state = pickle.load(f)
        cards: list[MovieCard] = state["cards"]
        index = HybridIndex(
            titles=[card.title for card in cards],
            genres=[card.genres for card in cards],
            prior=state["prior"],
            popular_order=state["popular_order"],
            genre_popular=state["genre_popular"],
            content_idx=state["content_idx"],
            content_score=state["content_score"],
            tfidf=load_npz(artifact_path / TFIDF_FILE).tocsr(),
            svd=state["svd"],
        )
        return cls(
            info=info,
            cards=cards,
            id_to_idx=state["id_to_idx"],
            index=index,
            similar_idx=state["similar_idx"],
            similar_score=state["similar_score"],
            similar_kind=state["similar_kind"],
            user_ratings=state["user_ratings"],
            user_top_k=state["user_top_k"],
            vectorizer=state["vectorizer"],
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
