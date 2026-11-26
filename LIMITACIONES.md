# Limitaciones conocidas y puntos a analizar

Cosas que el hito M0 deja a propósito o que no cumple todavía. No bloquean el trabajo de M1, pero conviene revisarlas antes de la entrega.

## Warm start de 23 s (meta: menos de 10 s)

- **Qué pasa:** con el esqueleto de M0, `docker compose down` + `up` tarda unos 23 s hasta que todos los servicios están sanos. El PLAN.md (§14) pide menos de 10 s hasta `READY`.
- **Qué se sabe:** Mongo tarda unos 7 s en estar sano en warm start y los servicios Python esperan por `depends_on` en cadena (mongo y rabbitmq, después los servicios, después el gateway y el frontend). No se midió cuánto aporta cada tramo.
- **A analizar:** medir el tiempo por servicio, evaluar el `start_period` y el `interval` de los healthchecks, y paralelizar el arranque donde la dependencia no sea real. Se mide de nuevo en M3, cuando el recommender cargue artefactos.

## Roles de Mongo por colección: resuelto

- **Qué pasaba:** `ingest`, `recommender` y `assistant` tenían `readWrite` sobre toda la base `dcicflix`; que cada uno escribiera solo sus colecciones era una convención.
- **Qué se hizo:** `02-create-users.sh` crea un rol por servicio con acceso solo a lo que usa: `ingest` escribe `reviews` e `interaction_log` y lee `movies` y `system_state`; `recommender` lee `movies` y `reviews` y escribe `system_state`; `assistant` solo usa `llm_cache`. El gateway sigue con lectura.
- **Excepción:** el curator conserva `readWrite` sobre la base, porque publica renombrando colecciones y `renameCollectionSameDB` solo se otorga sobre la base entera.
- **Alcance:** los usuarios se crean en el initdb, así que el cambio vale desde el próximo cold start (`docker compose down -v`).

## Votos que llegan durante una curación nueva

- **Qué pasa:** cuando sube `RULES_VERSION`, el curator lee las reseñas `source: user` de `reviews` justo antes del rename y las pasa al catálogo nuevo. Un voto que el `ingest-worker` escriba entre esa lectura y el rename se pierde, aunque `interaction_log` diga `persisted`.
- **Por qué quedó así:** en `CURATING` el gateway rechaza votos nuevos, así que solo puede pasar con mensajes que ya estaban en la cola, en una ventana de segundos. Cerrarla del todo pide coordinar al curator con el worker (pausar el consumo o escribir en las dos colecciones).
- **A analizar:** si la prueba de resiliencia de mensajes de M2 lo muestra, pausar el consumo de `ingest.interactions` mientras `curation.status=running`.
