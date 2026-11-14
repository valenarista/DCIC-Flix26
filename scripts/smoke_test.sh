#!/bin/sh
# Levanta el sistema, espera a que todo esté sano y prueba endpoints a través de nginx.
# Uso: scripts/smoke_test.sh [--no-up]   (--no-up asume el sistema ya levantado)
set -u

BASE_URL="http://localhost:${FRONTEND_PORT:-8080}"
WAIT_SECONDS=${SMOKE_WAIT_SECONDS:-900}

if [ "${1:-}" != "--no-up" ]; then
  docker compose up --build -d || exit 1
fi

# Sano = corriendo (y healthy si define healthcheck) o terminado con exit 0.
# Los de un solo uso siguen "corriendo" mientras trabajan (ollama-init descarga el modelo):
# solo cuentan cuando terminan.
ONE_SHOT="curator ollama-init"
echo "Esperando a que los servicios estén sanos (máx. ${WAIT_SECONDS}s)..."
deadline=$(( $(date +%s) + WAIT_SECONDS ))
while :; do
  pending=""
  failed=""
  for row in $(docker compose ps -a --format '{{.Service}}|{{.State}}|{{.Health}}|{{.ExitCode}}'); do
    service=${row%%|*}; rest=${row#*|}
    state=${rest%%|*}; rest=${rest#*|}
    health=${rest%%|*}; exit_code=${rest#*|}
    case "$state" in
      running)
        case " $ONE_SHOT " in
          *" $service "*) pending="$pending $service" ;;
          *) [ -z "$health" ] || [ "$health" = healthy ] || pending="$pending $service" ;;
        esac ;;
      exited) [ "$exit_code" = 0 ] || failed="$failed $service" ;;
      *) pending="$pending $service" ;;
    esac
  done
  if [ -n "$failed" ]; then
    echo "FAIL  terminaron con error:$failed"
    exit 1
  fi
  [ -z "$pending" ] && break
  if [ "$(date +%s)" -ge "$deadline" ]; then
    echo "FAIL  no están sanos tras ${WAIT_SECONDS}s:$pending"
    exit 1
  fi
  sleep 3
done
echo "Todos los servicios sanos"

failures=0
body_file=$(mktemp)
trap 'rm -f "$body_file"' EXIT

check() {
  description=$1; path=$2; expected=$3
  code=$(curl -s -m 10 -o "$body_file" -w '%{http_code}' "$BASE_URL$path")
  if [ "$code" = 200 ] && grep -qF -- "$expected" "$body_file"; then
    echo "ok    $description"
  else
    echo "FAIL  $description (HTTP $code)"
    failures=$((failures + 1))
  fi
}

check "SPA en /" / '<div id="root">'
check "SPA por URL directa en /audit" /audit '<div id="root">'
check "/api/status devuelve la fase" /api/status '"phase"'
check "/api/movies devuelve el catálogo" '/api/movies?page=1&size=5' '"items"'
check "/api/genres devuelve géneros" /api/genres '['
check "OpenAPI servido en /api/openapi.json" /api/openapi.json '"/api/movies"'

if [ "$failures" -ne 0 ]; then
  echo "Smoke test: $failures comprobación(es) fallaron"
  exit 1
fi
echo "Smoke test superado"
