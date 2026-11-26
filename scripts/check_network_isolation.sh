#!/bin/sh
# Verifica que el frontend no resuelve ni alcanza a Mongo y que sí alcanza al gateway.
# Termina con código distinto de 0 si alguna comprobación falla.
# Sin frontend corriendo, usa un contenedor descartable conectado solo a edge_net,
# que es la única red del frontend.
set -u

PROJECT=dcicflix26
PROBE_IMAGE=busybox:1.37.0
failures=0

if [ -n "$(docker compose ps --status running -q frontend 2>/dev/null)" ]; then
  echo "Probando desde el contenedor frontend"
  probe() { docker compose exec -T frontend "$@"; }
else
  echo "Frontend no está corriendo: se prueba desde un contenedor descartable en edge_net"
  probe() { docker run --rm --network "${PROJECT}_edge_net" "$PROBE_IMAGE" "$@"; }
fi

expect_failure() {
  description=$1
  shift
  if probe "$@" >/dev/null 2>&1; then
    echo "FAIL  $description"
    failures=$((failures + 1))
  else
    echo "ok    $description"
  fi
}

expect_success() {
  description=$1
  shift
  if probe "$@" >/dev/null 2>&1; then
    echo "ok    $description"
  else
    echo "FAIL  $description"
    failures=$((failures + 1))
  fi
}

# wget escribe a stdout (-O-) y la salida se descarta acá: Git Bash en Windows convierte
# /dev/null en "nul" y, sin root en el contenedor, wget fallaba por permisos y no por la red.
mongo_ip=$(docker inspect -f "{{(index .NetworkSettings.Networks \"${PROJECT}_data_net\").IPAddress}}" "${PROJECT}-mongo-1")

# El código de salida de nslookup de busybox no distingue "no existe" de "sin respuesta":
# se mira si la salida trae una resolución ("Name:").
expect_failure "el frontend no resuelve el nombre mongo" sh -c 'nslookup mongo | grep -q "^Name:"'
expect_failure "el frontend no alcanza mongo:27017" wget -T 2 -q -O- http://mongo:27017
expect_failure "el frontend no tiene ruta a la IP de mongo ($mongo_ip)" \
  wget -T 2 -q -O- "http://${mongo_ip}:27017"
expect_success "el frontend alcanza gateway:8000/health" \
  wget -T 2 -q -O- http://gateway:8000/health

if [ "$failures" -ne 0 ]; then
  echo "Aislamiento de red: $failures comprobación(es) fallaron"
  exit 1
fi
echo "Aislamiento de red verificado"
