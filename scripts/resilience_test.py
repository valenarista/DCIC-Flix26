"""Prueba de resiliencia de mensajes a través de nginx y docker compose (PLAN.md §5.2, §14).

    python scripts/resilience_test.py [--base-url http://localhost:8080] [--votes 50] [--keep]

Con el `ingest-worker` detenido envía N votos y comprueba que quedan en la cola; reinicia
`rabbitmq` con esos mensajes adentro y comprueba que no se pierde ninguno; relanza el worker
y espera que los N queden persistidos, sin duplicados ni mensajes en la DLQ. Después reinicia
`rabbitmq` con el worker corriendo y comprueba que los votos siguientes se procesan, es decir,
que el worker recuperó su consumidor al reconectar. Al final borra
las reseñas de prueba (salvo `--keep`); el recomendador conserva el fold-in hasta reentrenar.

Solo biblioteca estándar. Se corre desde la raíz del repo con el sistema levantado. Sale con
código 1 si alguna comprobación falla y con 2 si el sistema no acepta votos."""

import argparse
import json
import subprocess
import sys
import time
import urllib.error
import urllib.request

QUEUE = "ingest.interactions"
DLQ = "ingest.interactions.dlq"
PERSIST_TIMEOUT_S = 180
RECONNECT_VOTES = 5
RECONNECT_TIMEOUT_S = 60
HEALTH_TIMEOUT_S = 120


class Failed(Exception):
    pass


class Api:
    def __init__(self, base_url: str) -> None:
        self._base = base_url.rstrip("/")

    def request(self, method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(
            self._base + path,
            data=data,
            method=method,
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as response:
                return response.status, json.loads(response.read() or b"null")
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read() or b"null")

    def get(self, path: str) -> dict:
        status, body = self.request("GET", path)
        if status != 200:
            raise Failed(f"GET {path} respondió {status}: {body}")
        return body


def compose(*args: str) -> str:
    result = subprocess.run(
        ["docker", "compose", *args], capture_output=True, text=True, encoding="utf-8"
    )
    if result.returncode != 0:
        raise Failed(f"docker compose {' '.join(args)} falló: {result.stderr.strip()}")
    return result.stdout


def queue_depths() -> dict[str, int]:
    out = compose(
        "exec",
        "-T",
        "rabbitmq",
        "rabbitmqctl",
        "-q",
        "list_queues",
        "name",
        "messages",
        "--formatter",
        "json",
    )
    return {q["name"]: q["messages"] for q in json.loads(out)}


def mongo_eval(db: str, script: str) -> str:
    # Las credenciales se leen dentro del contenedor: no pasan por esta máquina.
    return compose(
        "exec",
        "-T",
        "mongo",
        "sh",
        "-c",
        'mongosh --quiet -u "$MONGO_INITDB_ROOT_USERNAME" -p "$MONGO_INITDB_ROOT_PASSWORD" '
        '--authenticationDatabase admin "$1" --eval "$2"',
        "_",
        db,
        script,
    ).strip()


def wait_healthy(service: str) -> None:
    deadline = time.monotonic() + HEALTH_TIMEOUT_S
    while time.monotonic() < deadline:
        out = compose("ps", "--format", "{{.Health}}", service).strip()
        if out == "healthy":
            return
        time.sleep(2)
    raise Failed(f"{service} no quedó healthy en {HEALTH_TIMEOUT_S}s")


def wait_depth(expected: int, queue: str = QUEUE) -> int:
    """La cola quorum tarda unos segundos en elegir líder tras el reinicio, y sus contadores
    se actualizan con unos segundos de atraso respecto de los acks."""
    deadline = time.monotonic() + 30
    depth = -1
    while time.monotonic() < deadline:
        try:
            depth = queue_depths().get(queue, 0)
        except Failed:
            depth = -1
        if depth == expected:
            return depth
        time.sleep(1)
    return depth


def pick_targets(api: Api, votes: int) -> tuple[str, list[str]]:
    """Un usuario existente (el worker rechaza los desconocidos) y películas que no reseñó,
    para que cada voto cree una reseña nueva y la limpieza no pise datos reales."""
    user = min(api.get("/api/users?limit=100"), key=lambda u: u["review_count"])
    reviewed = {
        r["movie_id"] for r in api.get(f"/api/users/{user['user_id']}/reviews?size=100")["items"]
    }
    movies: list[str] = []
    page = 1
    while len(movies) < votes:
        items = api.get(f"/api/movies?page={page}&size=100")["items"]
        if not items:
            raise Failed(f"El catálogo no tiene {votes} películas sin reseñar por el usuario")
        movies += [m["id"] for m in items if m["id"] not in reviewed][: votes - len(movies)]
        page += 1
    return user["user_id"], movies


def check(condition: bool, message: str) -> None:
    if not condition:
        raise Failed(message)
    print(f"ok    {message}")


def send_votes(
    api: Api, user_id: str, movies: list[str], label: str, retry_s: float = 0
) -> list[str]:
    """Con `retry_s`, un 503 se reintenta: tras un reinicio del broker el gateway tarda unos
    segundos en reconectar."""
    ids: list[str] = []
    for n, movie_id in enumerate(movies, 1):
        deadline = time.monotonic() + retry_s
        while True:
            status, body = api.request(
                "POST",
                "/api/interactions",
                {
                    "user_id": user_id,
                    "movie_id": movie_id,
                    "rating": n % 5 + 1,
                    "text": f"Prueba de resiliencia de mensajes, {label} {n}.",
                },
            )
            if status == 503 and time.monotonic() < deadline:
                time.sleep(1)
                continue
            if status != 202:
                raise Failed(f"El voto {label} {n} respondió {status}: {body}")
            ids.append(body["interaction_id"])
            break
    return ids


def wait_processed(api: Api, ids: list[str], timeout_s: float) -> dict[str, dict]:
    deadline = time.monotonic() + timeout_s
    pending = set(ids)
    results: dict[str, dict] = {}
    while pending and time.monotonic() < deadline:
        for interaction_id in list(pending):
            body = api.get(f"/api/interactions/{interaction_id}")
            if body["status"] != "pending":
                results[interaction_id] = body
                pending.discard(interaction_id)
        if pending:
            time.sleep(1)
    return results


def count_persisted(results: dict[str, dict]) -> int:
    return sum(1 for r in results.values() if r["status"] == "persisted" and not r.get("reason"))


def run(api: Api, votes: int, db: str, keep: bool) -> None:
    user_id, movies = pick_targets(api, votes + RECONNECT_VOTES)
    before = queue_depths()
    base_depth, base_dlq = before.get(QUEUE, 0), before.get(DLQ, 0)

    print(f"Deteniendo ingest-worker y enviando {votes} votos de {user_id}...")
    compose("stop", "ingest-worker")
    try:
        ids = send_votes(api, user_id, movies[:votes], "voto")
        check(len(ids) == votes, f"{votes} votos aceptados con 202 y el worker detenido")
        check(
            wait_depth(base_depth + votes) == base_depth + votes,
            f"{votes} mensajes esperando en {QUEUE}",
        )
        statuses = {api.get(f"/api/interactions/{i}")["status"] for i in ids}
        check(statuses == {"pending"}, "todos figuran como pending")

        print("Reiniciando rabbitmq con los mensajes en la cola...")
        compose("restart", "rabbitmq")
        wait_healthy("rabbitmq")
        depth = wait_depth(base_depth + votes)
        check(
            depth == base_depth + votes,
            f"tras el reinicio siguen los {votes} mensajes (hay {depth - base_depth})",
        )
    finally:
        print("Relanzando ingest-worker...")
        compose("start", "ingest-worker")

    results = wait_processed(api, ids, PERSIST_TIMEOUT_S)
    pending = votes - len(results)
    check(not pending, f"ningún voto quedó pending tras relanzar el worker ({pending} pendientes)")
    persisted = count_persisted(results)
    check(persisted == votes, f"{persisted} de {votes} persistidos")

    print("Reiniciando rabbitmq con el worker corriendo...")
    compose("restart", "rabbitmq")
    wait_healthy("rabbitmq")
    later = send_votes(api, user_id, movies[votes:], "voto tras reconectar", retry_s=30)
    persisted = count_persisted(wait_processed(api, later, RECONNECT_TIMEOUT_S))
    check(
        persisted == RECONNECT_VOTES,
        f"{persisted} de {RECONNECT_VOTES} votos enviados tras reiniciar rabbitmq persistidos "
        "(el worker debe recuperar su consumidor al reconectar)",
    )

    all_ids = ids + later
    ids_js = json.dumps(all_ids)
    stored = int(
        mongo_eval(db, f"db.reviews.countDocuments({{interaction_id: {{$in: {ids_js}}}}})")
    )
    check(
        stored == len(all_ids),
        f"{stored} reseñas en Mongo para {len(all_ids)} votos (sin duplicados)",
    )
    check(wait_depth(base_depth) == base_depth, f"{QUEUE} vacía de mensajes de la prueba")
    check(wait_depth(base_dlq, DLQ) == base_dlq, "ningún mensaje nuevo en la DLQ")

    if not keep:
        mongo_eval(
            db,
            f"db.reviews.deleteMany({{interaction_id: {{$in: {ids_js}}}}}); "
            f"db.interaction_log.deleteMany({{_id: {{$in: {ids_js}}}}})",
        )
        print("Reseñas de prueba borradas")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base-url", default="http://localhost:8080")
    parser.add_argument("--votes", type=int, default=50)
    parser.add_argument("--mongo-db", default="dcicflix")
    parser.add_argument("--keep", action="store_true", help="no borrar las reseñas de prueba")
    args = parser.parse_args()
    # La consola de Windows usa cp1252 por defecto y rompe los acentos.
    sys.stdout.reconfigure(encoding="utf-8")

    api = Api(args.base_url)
    try:
        status = api.get("/api/status")
    except (Failed, OSError) as exc:
        sys.stderr.write(f"No se pudo leer /api/status: {exc}\n")
        return 2
    if not status.get("features", {}).get("interactions"):
        sys.stderr.write(f"El sistema no acepta votos (fase {status.get('phase')}).\n")
        return 2

    try:
        run(api, args.votes, args.mongo_db, args.keep)
    except Failed as exc:
        print(f"FAIL  {exc}")
        return 1
    print("Prueba de resiliencia superada")
    return 0


if __name__ == "__main__":
    sys.exit(main())
