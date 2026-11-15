"""Benchmark de modelos LLM para la imputación de ratings (L01, decisión D3 de PLAN.md).

Mide, por modelo y nivel de concurrencia, latencia y exactitud contra reseñas con rating
conocido. Lee dataset/reviews.json.gz directo: es lo mismo que importa el initdb, sin
transformar, y así no hace falta levantar Mongo.

Uso, con Ollama publicado por docker-compose.dev.yml y los modelos ya descargados:
    python scripts/bench_llm.py --output bench-llm.json
"""

import argparse
import gzip
import json
import random
import re
import statistics
import time
import urllib.request
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path

DEFAULT_MODELS = ["qwen2.5:3b", "qwen2.5:1.5b", "llama3.2:3b"]
STARS = range(1, 6)
MAX_RETRIES = 2
REQUEST_TIMEOUT_S = 300

# Muchas reseñas declaran la nota en el texto ("A well-earned 4 stars"): evaluar con ellas
# premiaría leer un número en lugar de interpretar el tono, que es lo que L01 necesita.
RATING_IN_TEXT = re.compile(
    r"\b(?:\d+(?:[.,]\d+)?|zero|one|two|three|four|five|ten)\s*-?\s*"
    r"(?:stars?\b|/\s*\d+|out of\b)",
    re.IGNORECASE,
)

RUBRIC = """You infer the star rating (1 to 5) that the author of a movie review gave.
1: strongly negative, the author regrets watching it.
2: mostly negative, with a few redeeming points.
3: mixed or lukewarm: watchable, decent, forgettable.
4: clearly positive, with minor reservations.
5: enthusiastic, no meaningful flaws."""

SINGLE_ANSWER = """Answer only with JSON: "rating" (integer 1-5), "confidence" (number 0-1) and
"rationale" (at most {rationale_words} words)."""

BATCH_ANSWER = """You will receive several numbered reviews. Answer only with JSON: "ratings",
an array with one integer 1-5 per review, in the same order."""

RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "rating": {"type": "integer", "minimum": 1, "maximum": 5},
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
        "rationale": {"type": "string"},
    },
    "required": ["rating", "confidence", "rationale"],
    "additionalProperties": False,
}


def batch_schema(size: int) -> dict:
    return {
        "type": "object",
        "properties": {
            "ratings": {
                "type": "array",
                "items": {"type": "integer", "minimum": 1, "maximum": 5},
                "minItems": size,
                "maxItems": size,
            }
        },
        "required": ["ratings"],
        "additionalProperties": False,
    }


@dataclass(frozen=True)
class Review:
    id: str
    text: str
    rating: int


@dataclass(frozen=True)
class Prediction:
    review_id: str
    expected: int
    predicted: int | None
    confidence: float | None
    attempts: int
    latency_s: float


def load_reviews(path: Path) -> tuple[list[Review], int, int]:
    """Devuelve las evaluables, cuántas se excluyeron por nota en el texto y cuántas
    tienen rating nulo con comentario (las que L01 tendrá que imputar)."""
    usable, leaky, pending = [], 0, 0
    with gzip.open(path, "rt", encoding="utf-8") as lines:
        for line in lines:
            if not line.strip():
                continue
            doc = json.loads(line)
            text, rating = doc.get("comment"), doc.get("rating")
            if not isinstance(text, str) or not text.strip():
                continue
            if rating is None:
                pending += 1
            elif type(rating) is int and rating in STARS:
                if RATING_IN_TEXT.search(text):
                    leaky += 1
                else:
                    usable.append(Review(doc["_id"]["$oid"], text.strip(), rating))
    return usable, leaky, pending


def stratified_sample(
    reviews: list[Review], per_star: int, seed: int
) -> tuple[list[Review], list[Review]]:
    """Una reseña por estrella para el few-shot y `per_star` por estrella para evaluar."""
    by_star: dict[int, list[Review]] = defaultdict(list)
    for review in reviews:
        by_star[review.rating].append(review)
    rng = random.Random(seed)
    few_shot, evaluation = [], []
    for star in STARS:
        picked = rng.sample(by_star[star], per_star + 1)
        few_shot.append(picked[0])
        evaluation.extend(picked[1:])
    rng.shuffle(evaluation)
    return few_shot, evaluation


def build_system_prompt(few_shot: list[Review], answer: str) -> str:
    examples = "\n".join(f'Review: "{r.text}"\nRating: {r.rating}' for r in few_shot)
    return f"{RUBRIC}\n{answer}\n\nExamples:\n{examples}"


def post_json(url: str, payload: dict) -> dict:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_S) as response:
        return json.load(response)


def chat(base_url: str, model: str, system: str, user: str, schema: dict) -> str:
    """Misma API compatible con OpenAI que usará shared/llm.py (PLAN.md §2)."""
    body = post_json(
        f"{base_url}/v1/chat/completions",
        {
            "model": model,
            "temperature": 0,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "rating", "schema": schema, "strict": True},
            },
        },
    )
    return body["choices"][0]["message"]["content"]


def parse_answer(content: str) -> tuple[int, float] | None:
    try:
        answer = json.loads(content)
    except json.JSONDecodeError:
        return None
    rating, confidence = answer.get("rating"), answer.get("confidence")
    if type(rating) is not int or rating not in STARS:
        return None
    if not isinstance(confidence, int | float) or not 0 <= confidence <= 1:
        return None
    return rating, float(confidence)


def predict(base_url: str, model: str, system: str, review: Review) -> Prediction:
    started = time.perf_counter()
    for attempt in range(1, MAX_RETRIES + 2):
        content = chat(base_url, model, system, f'Review: "{review.text}"', RESPONSE_SCHEMA)
        parsed = parse_answer(content)
        if parsed:
            return Prediction(
                review.id, review.rating, *parsed, attempt, time.perf_counter() - started
            )
    return Prediction(
        review.id, review.rating, None, None, MAX_RETRIES + 1, time.perf_counter() - started
    )


def predict_batch(base_url: str, model: str, system: str, batch: list[Review]) -> list[Prediction]:
    """Un pedido para varias reseñas: solo devuelve ratings, sin confianza ni justificación.
    La latencia de cada predicción es la del pedido completo."""
    user = "\n".join(f'{i}. "{r.text}"' for i, r in enumerate(batch, start=1))
    schema = batch_schema(len(batch))
    started = time.perf_counter()
    for attempt in range(1, MAX_RETRIES + 2):
        try:
            ratings = json.loads(chat(base_url, model, system, user, schema)).get("ratings")
        except json.JSONDecodeError:
            continue
        if (
            isinstance(ratings, list)
            and len(ratings) == len(batch)
            and all(type(x) is int and x in STARS for x in ratings)
        ):
            latency = time.perf_counter() - started
            return [
                Prediction(r.id, r.rating, x, None, attempt, latency)
                for r, x in zip(batch, ratings, strict=True)
            ]
    latency = time.perf_counter() - started
    return [Prediction(r.id, r.rating, None, None, MAX_RETRIES + 1, latency) for r in batch]


def percentile(values: list[float], q: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(q * (len(ordered) - 1)))]


def summarize(predictions: list[Prediction], wall_s: float, pending: int) -> dict:
    """Las no resueltas cuentan como error en la exactitud y quedan fuera del MAE."""
    resolved = [p for p in predictions if p.predicted is not None]
    latencies = [p.latency_s for p in predictions]
    throughput = len(predictions) / wall_s
    confusion = Counter((p.expected, p.predicted) for p in resolved)
    return {
        "n": len(predictions),
        "exact": sum(p.predicted == p.expected for p in predictions) / len(predictions),
        "within_1": sum(
            p.predicted is not None and abs(p.predicted - p.expected) <= 1 for p in predictions
        )
        / len(predictions),
        "mae": statistics.fmean(abs(p.predicted - p.expected) for p in resolved)
        if resolved
        else None,
        "unresolved": len(predictions) - len(resolved),
        "retries": sum(p.attempts - 1 for p in predictions),
        "latency_p50_s": percentile(latencies, 0.5),
        "latency_p95_s": percentile(latencies, 0.95),
        "throughput_per_s": throughput,
        "projected_l01_min": pending / throughput / 60,
        "confusion": [
            [confusion[(expected, predicted)] for predicted in STARS] for expected in STARS
        ],
    }


def available_models(base_url: str) -> set[str]:
    with urllib.request.urlopen(f"{base_url}/api/tags", timeout=10) as response:
        return {m["name"] for m in json.load(response)["models"]}


def run_model(
    base_url: str,
    model: str,
    system: str,
    sample: list[Review],
    concurrencies: list[int],
    batch_size: int,
    pending: int,
) -> list[dict]:
    started = time.perf_counter()
    chat(base_url, model, system, "Warm-up.", RESPONSE_SCHEMA)
    load_s = time.perf_counter() - started
    print(f"{model}: loaded in {load_s:.1f}s")

    batches = [sample[i : i + batch_size] for i in range(0, len(sample), batch_size)]
    results = []
    for concurrency in concurrencies:
        started = time.perf_counter()
        with ThreadPoolExecutor(max_workers=concurrency) as pool:
            if batch_size == 1:
                predictions = list(pool.map(lambda r: predict(base_url, model, system, r), sample))
            else:
                chunks = pool.map(lambda b: predict_batch(base_url, model, system, b), batches)
                predictions = [p for chunk in chunks for p in chunk]
        wall_s = time.perf_counter() - started
        metrics = summarize(predictions, wall_s, pending)
        print(
            f"{model} c={concurrency}: exact={metrics['exact']:.0%} "
            f"±1={metrics['within_1']:.0%} {metrics['throughput_per_s']:.2f} rev/s"
        )
        results.append(
            {
                "model": model,
                "concurrency": concurrency,
                "batch_size": batch_size,
                "load_s": load_s,
                "wall_s": wall_s,
                **metrics,
                "predictions": [asdict(p) for p in predictions],
            }
        )
    return results


def print_report(results: list[dict]) -> None:
    header = (
        f"{'model':<14}{'c':>3}{'p50 s':>8}{'p95 s':>8}{'rev/s':>8}{'L01 min':>9}"
        f"{'exact':>7}{'±1':>6}{'MAE':>6}{'unres':>7}"
    )
    print(f"\n{header}\n{'-' * len(header)}")
    for r in results:
        mae = f"{r['mae']:.2f}" if r["mae"] is not None else "-"
        print(
            f"{r['model']:<14}{r['concurrency']:>3}{r['latency_p50_s']:>8.2f}"
            f"{r['latency_p95_s']:>8.2f}{r['throughput_per_s']:>8.2f}"
            f"{r['projected_l01_min']:>9.1f}{r['exact']:>7.0%}{r['within_1']:>6.0%}"
            f"{mae:>6}{r['unresolved']:>7}"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base-url", default="http://localhost:11434")
    parser.add_argument("--models", nargs="+", default=DEFAULT_MODELS)
    parser.add_argument("--dataset", type=Path, default=Path("dataset/reviews.json.gz"))
    parser.add_argument("--per-star", type=int, default=10)
    parser.add_argument("--concurrency", type=int, nargs="+", default=[1, 4])
    parser.add_argument("--rationale-words", type=int, default=25)
    parser.add_argument("--batch-size", type=int, default=1)
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    missing = set(args.models) - available_models(args.base_url)
    if missing:
        parser.error(
            f"models not pulled: {', '.join(sorted(missing))} "
            "(docker compose exec ollama ollama pull <model>)"
        )

    usable, leaky, pending = load_reviews(args.dataset)
    few_shot, sample = stratified_sample(usable, args.per_star, args.seed)
    answer = (
        SINGLE_ANSWER.replace("{rationale_words}", str(args.rationale_words))
        if args.batch_size == 1
        else BATCH_ANSWER
    )
    system = build_system_prompt(few_shot, answer)
    print(
        f"usable={len(usable)} excluded_rating_in_text={leaky} "
        f"pending_l01={pending} sample={len(sample)}"
    )

    results = []
    for model in args.models:
        results.extend(
            run_model(
                args.base_url, model, system, sample, args.concurrency, args.batch_size, pending
            )
        )
    print_report(results)

    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(
            json.dumps(
                {
                    "seed": args.seed,
                    "per_star": args.per_star,
                    "rationale_words": args.rationale_words,
                    "batch_size": args.batch_size,
                    "excluded_rating_in_text": leaky,
                    "pending_l01": pending,
                    "few_shot_ids": [r.id for r in few_shot],
                    "system_prompt": system,
                    "results": results,
                },
                indent=2,
            ),
            encoding="utf-8",
        )


if __name__ == "__main__":
    main()
