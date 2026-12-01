# Limitaciones conocidas y puntos a analizar

Puntos de diseño que quedaron abiertos tras M0 y cómo se resolvieron de cara a la entrega, junto con sus límites conocidos.

## Warm start: resuelto (8,2–9,0 s, meta: menos de 10 s)

- **Qué pasaba:** en M0 `docker compose down` + `up` tardaba 23 s, y 13,7 s al empezar M3. El tiempo no era el arranque de cada servicio sino la espera entre eslabones de `depends_on`: cada healthcheck corría cada 5 s y los servicios Python recién arrancaban cuando RabbitMQ (~6 s de arranque) estaba sano.
- **Qué se hizo:** `start_interval: 1s` en todos los healthchecks; healthcheck de RabbitMQ por puerto en lugar de `rabbitmq-diagnostics` (3 ms contra ~0,5 s por chequeo); los servicios Python dependen de `rabbitmq` con `service_started` y `connect_broker` reintenta cada 1 s; el frontend depende del gateway con `service_started` (nginx ya lo resuelve en cada request).
- **Medición:** `READY` a los 8,5 s en tres corridas seguidas, en la máquina de desarrollo. En el clon limpio de M3 (30/11): 8,2–9,0 s en cinco corridas seguidas.
- **Efecto visible:** durante el warm start los servicios loguean 3 o 4 advertencias de reintento hacia RabbitMQ hasta que abre el puerto.
- **DEGRADED al arrancar (resuelto):** el gateway arranca antes de que el recommender abra su puerto, y el `ready` de `system_state` es de la corrida anterior. En 2 de 3 warm starts el sondeo fallaba y la interfaz mostraba "El recomendador no responde" durante ~6,5 s, hasta el siguiente sondeo de 5 s. Mientras está en DEGRADED el gateway ahora sondea cada 1 s: en tres corridas seguidas llegó a `READY` en 8,3–9,3 s, sin pasar por DEGRADED. En el clon limpio de M3 igual apareció un DEGRADED de ~0,4 s en 2 de 6 warm starts: si el primer sondeo caía justo antes de que el recommender abriera el puerto, la fase se publicaba hasta el sondeo siguiente. Ahora, hasta que el recommender responda por primera vez (y durante 15 s como máximo), el gateway muestra `INDEXING` con "Cargando el motor de recomendaciones". Si el recommender ya respondió y después se cae, sigue pasando a DEGRADED en el acto. En cinco warm starts con el fix: 0 DEGRADED.

## Roles de Mongo por colección: resuelto

- **Qué pasaba:** `ingest`, `recommender` y `assistant` tenían `readWrite` sobre toda la base `dcicflix`; que cada uno escribiera solo sus colecciones era una convención.
- **Qué se hizo:** `02-create-users.sh` crea un rol por servicio con acceso solo a lo que usa: `ingest` escribe `reviews` e `interaction_log` y lee `movies` y `system_state`; `recommender` lee `movies` y `reviews` y escribe `system_state`; `assistant` lee `movies` (para el RAG del chat) y hace upsert en `llm_cache`. El gateway sigue con lectura.
- **Excepción:** el curator conserva `readWrite` sobre la base, porque publica renombrando colecciones y `renameCollectionSameDB` solo se otorga sobre la base entera.
- **Alcance:** los usuarios se crean en el initdb, así que el cambio vale desde el próximo cold start (`docker compose down -v`).

## Votos que llegan durante una curación nueva: resuelto

- **Qué pasaba:** cuando sube `RULES_VERSION`, el curator lee las reseñas `source: user` de `reviews` justo antes del rename y las pasa al catálogo nuevo. Un voto que el `ingest-worker` escribiera entre esa lectura y el rename se perdía, aunque `interaction_log` dijera `persisted`.
- **Qué se hizo:** mientras `curation.status=running`, el worker retiene los mensajes sin ack y consulta `system_state` cada 2 s; cuando la curación termina (o falla), los procesa. El gateway ya rechaza votos nuevos en `CURATING`, así que solo esperan los que estaban en la cola. Verificado contra el stack forzando `running` en `system_state`: los votos quedan `pending` y pasan a `persisted` al volver a `done`.
- **Límite:** RabbitMQ cierra el canal si un mensaje queda sin ack más de `consumer_timeout` (30 min por defecto). Una curación nueva tarda segundos con la caché del LLM, pero si alguna superara los 30 min, los mensajes retenidos se reentregan (suma una entrega contra `x-delivery-limit: 5`) y el canal robusto reconecta.
