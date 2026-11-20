import re

import numpy as np
from scipy.sparse import csr_matrix
from sklearn.feature_extraction.text import TfidfVectorizer

from app.catalog import MovieRecord

TOP_K_CONTENT = 50
BLOCK_SIZE = 256
SPACES_RE = re.compile(r"\s+")
QUERY_WORD_RE = re.compile(r"[^\s,;:.?!]+")


def _token(text: str) -> str:
    return SPACES_RE.sub("_", text.strip().lower())


def build_soup(movie: MovieRecord) -> str:
    """Metadata soup (PLAN.md §7.2): géneros y directores duplicados pesan más que el
    reparto; los nombres se vuelven un token para que "Michael Mann" no matchee "Mann"."""
    genres = [_token(g) for g in movie.genres if g.strip()]
    directors = [_token(d) for d in movie.directors if d.strip()]
    cast = [_token(c) for c in movie.cast[:5] if c.strip()]
    plot = movie.plot.strip() if movie.plot else ""
    body = f"{movie.title} {plot}".strip()
    return f"{' '.join(genres * 2 + directors * 2 + cast)} {body}".strip()


def expand_search_query(query: str) -> str:
    """Agrega bi/trigramas con `_` para matchear nombres compuestos indexados en el soup."""
    words = [w.lower() for w in QUERY_WORD_RE.findall(query)]
    joined = [
        "_".join(words[i : i + span]) for span in (2, 3) for i in range(len(words) - span + 1)
    ]
    return f"{query} {' '.join(joined)}".strip() if joined else query


def fit_tfidf(soups: list[str]) -> tuple[TfidfVectorizer | None, csr_matrix]:
    n_movies = len(soups)
    if n_movies == 0:
        return None, csr_matrix((0, 0), dtype=np.float32)
    # Con catálogos de prueba diminutos min_df=2 y las stop words dejan el vocabulario vacío.
    large = n_movies >= 100
    vectorizer = TfidfVectorizer(
        ngram_range=(1, 2),
        min_df=2 if large else 1,
        max_features=50_000,
        stop_words="english" if large else None,
        dtype=np.float32,
    )
    try:
        return vectorizer, vectorizer.fit_transform(soups).tocsr()
    except ValueError:
        return None, csr_matrix((n_movies, 0), dtype=np.float32)


def top_k_neighbors(
    tfidf: csr_matrix, k: int = TOP_K_CONTENT, block_size: int = BLOCK_SIZE
) -> tuple[np.ndarray, np.ndarray]:
    """Vecinos coseno top-k como arrays (N, k) rellenos con -1.

    Por bloques de filas: la matriz densa N x N (~1,5 GiB en float32) nunca existe."""
    n_movies = tfidf.shape[0]
    actual_k = max(0, min(k, n_movies - 1))
    neighbor_idx = np.full((n_movies, actual_k), -1, dtype=np.int32)
    neighbor_score = np.zeros((n_movies, actual_k), dtype=np.float32)
    if actual_k == 0 or tfidf.shape[1] == 0:
        return neighbor_idx, neighbor_score

    tfidf_t = tfidf.T.tocsr()
    for start in range(0, n_movies, block_size):
        end = min(start + block_size, n_movies)
        sims = (tfidf[start:end] @ tfidf_t).toarray()
        rows = np.arange(end - start)
        sims[rows, start + rows] = -1.0
        candidates = np.argpartition(sims, -actual_k, axis=1)[:, -actual_k:]
        scores = sims[rows[:, None], candidates]
        order = np.argsort(-scores, axis=1)
        sorted_idx = candidates[rows[:, None], order]
        sorted_scores = scores[rows[:, None], order]
        positive = sorted_scores > 0.0
        neighbor_idx[start:end] = np.where(positive, sorted_idx, -1)
        neighbor_score[start:end] = np.where(positive, sorted_scores, 0.0)
    return neighbor_idx, neighbor_score


def pair_cosine(tfidf: csr_matrix, left: np.ndarray, right: np.ndarray) -> np.ndarray:
    """Coseno de pares sueltos (filas ya normalizadas L2 por TfidfVectorizer)."""
    if left.size == 0 or tfidf.shape[1] == 0:
        return np.zeros(left.size, dtype=np.float32)
    products = tfidf[left].multiply(tfidf[right])
    return np.asarray(products.sum(axis=1), dtype=np.float32).ravel()
