"""Latencia de recomendaciones y similares medida a través de nginx (PLAN.md §7.3, §14).

    python scripts/bench_latency.py [--base-url http://localhost:8080] [--requests 500]

Solo biblioteca estándar, para correrlo con cualquier Python 3.12 sin instalar nada.
Usa una conexión keep-alive por endpoint, como el navegador. Sale con código 1 si algún
p95 supera el objetivo y con 2 si el sistema no está en READY."""

import argparse
import http.client
import json
import math
import random
import sys
import time
from typing import Self
from urllib.parse import urlsplit

TARGET_P95_MS = 100.0
WARMUP_REQUESTS = 20
SAMPLE_USERS = [f"usr_{n:04d}" for n in range(1, 2001)]


class Endpoint:
    def __init__(self, base_url: str) -> None:
        parts = urlsplit(base_url)
        host = parts.hostname or "localhost"
        if parts.scheme == "https":
            self._conn: http.client.HTTPConnection = http.client.HTTPSConnection(
                host, parts.port or 443, timeout=10
            )
        else:
            self._conn = http.client.HTTPConnection(host, parts.port or 80, timeout=10)

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_exc: object) -> None:
        self._conn.close()

    def get(self, path: str) -> tuple[int, bytes, float]:
        start = time.perf_counter()
        self._conn.request("GET", path)
        response = self._conn.getresponse()
        body = response.read()
        return response.status, body, (time.perf_counter() - start) * 1000


def percentile(values: list[float], q: float) -> float:
    ordered = sorted(values)
    return ordered[max(0, math.ceil(q * len(ordered)) - 1)]


def measure(endpoint: Endpoint, paths: list[str]) -> tuple[list[float], int]:
    timings: list[float] = []
    errors = 0
    for path in paths:
        status, body, elapsed = endpoint.get(path)
        if status != 200:
            errors += 1
            continue
        try:
            payload = json.loads(body)
        except ValueError:
            errors += 1
            continue
        # model_version es null cuando el gateway degrada a populares de MongoDB.
        if payload.get("model_version") is not None:
            timings.append(elapsed)
        else:
            errors += 1
    return timings, errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base-url", default="http://localhost:8080")
    parser.add_argument("--requests", type=int, default=500)
    parser.add_argument("--k", type=int, default=10)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    if args.requests <= 0 or args.k <= 0:
        parser.error("--requests y --k deben ser mayores a 0")
    rng = random.Random(args.seed)

    with Endpoint(args.base_url) as probe:
        status, body, _ = probe.get("/api/status")
        phase = json.loads(body).get("phase") if status == 200 else None
        if phase != "READY":
            sys.stderr.write(f"El sistema no está listo (fase {phase}); esperar a READY.\n")
            return 2

        # Películas reales para /similar: las que el propio recomendador devuelve.
        movie_ids: set[str] = set()
        for user in rng.sample(SAMPLE_USERS, 50):
            rec_status, body, _ = probe.get(f"/api/recommendations/users/{user}?k=50")
            if rec_status != 200:
                continue
            payload = json.loads(body)
            if payload.get("model_version") is None:
                sys.stderr.write(
                    "El gateway está devolviendo fallback (recommender no responde).\n"
                )
                return 2
            movie_ids.update(item["movie"]["id"] for item in payload.get("items", []))
    movies = sorted(movie_ids)
    if not movies:
        sys.stderr.write("No se obtuvieron películas del recomendador para medir /similar.\n")
        return 2

    k = args.k
    plans = {
        "recomendaciones por usuario": [
            f"/api/recommendations/users/{rng.choice(SAMPLE_USERS)}?k={k}"
            for _ in range(WARMUP_REQUESTS + args.requests)
        ],
        "películas similares": [
            f"/api/recommendations/movies/{rng.choice(movies)}/similar?k={k}"
            for _ in range(WARMUP_REQUESTS + args.requests)
        ],
    }

    sys.stdout.write(
        f"{args.requests} requests por endpoint contra {args.base_url} "
        f"(objetivo p95 < {TARGET_P95_MS:.0f} ms)\n\n"
        "| Endpoint | p50 (ms) | p95 (ms) | p99 (ms) | máx (ms) | errores |\n"
        "|---|---|---|---|---|---|\n"
    )
    failed = False
    for name, paths in plans.items():
        with Endpoint(args.base_url) as endpoint:
            measure(endpoint, paths[:WARMUP_REQUESTS])
            timings, errors = measure(endpoint, paths[WARMUP_REQUESTS:])
        if not timings:
            failed = True
            sys.stdout.write(f"| {name} | - | - | - | - | {errors} |\n")
            continue
        p95 = percentile(timings, 0.95)
        failed |= p95 >= TARGET_P95_MS or errors > 0
        sys.stdout.write(
            f"| {name} | {percentile(timings, 0.50):.1f} | {p95:.1f} | "
            f"{percentile(timings, 0.99):.1f} | {max(timings):.1f} | {errors} |\n"
        )
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
