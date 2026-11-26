# Limitaciones conocidas y puntos a analizar

Cosas que el hito M0 deja a propósito o que no cumple todavía. No bloquean el trabajo de M1, pero conviene revisarlas antes de la entrega.

## Warm start: resuelto (8,5 s, meta: menos de 10 s)

- **Qué pasaba:** en M0 `docker compose down` + `up` tardaba 23 s, y 13,7 s al empezar M3. El tiempo no era el arranque de cada servicio sino la espera entre eslabones de `depends_on`: cada healthcheck corría cada 5 s y los servicios Python recién arrancaban cuando RabbitMQ (~6 s de arranque) estaba sano.
- **Qué se hizo:** `start_interval: 1s` en todos los healthchecks; healthcheck de RabbitMQ por puerto en lugar de `rabbitmq-diagnostics` (3 ms contra ~0,5 s por chequeo); los servicios Python dependen de `rabbitmq` con `service_started` y `connect_broker` reintenta cada 1 s; el frontend depende del gateway con `service_started` (nginx ya lo resuelve en cada request).
- **Medición:** `READY` a los 8,5 s en tres corridas seguidas, en la máquina de desarrollo. Falta repetirla en el clon limpio de M3.
- **Efecto visible:** durante el warm start los servicios loguean 3 o 4 advertencias de reintento hacia RabbitMQ hasta que abre el puerto.

## Roles de Mongo por base, no por colección

- **Qué pasa:** `recommender` y `assistant` tienen el rol built-in `readWrite` sobre toda la base `dcicflix`, así que técnicamente podrían escribir en colecciones que no son suyas. Lo mismo vale para `ingest` y `curator` sobre sus bases. La separación de escritores por sección de `system_state` se respeta por convención, no por permisos.
- **Por qué quedó así:** los roles built-in se crean en el initdb sin lógica extra y el aislamiento de redes ya impide que cualquier servicio externo llegue a Mongo.
- **A analizar:** roles custom con privilegios por colección (por ejemplo `recommender` solo sobre `recommender_*` y `system_state`). Conviene hacerlo cuando cada servicio tenga definidas las colecciones que usa, en M1 o M2.

## Votos que llegan durante una curación nueva: resuelto

- **Qué pasaba:** cuando sube `RULES_VERSION`, el curator lee las reseñas `source: user` de `reviews` justo antes del rename y las pasa al catálogo nuevo. Un voto que el `ingest-worker` escribiera entre esa lectura y el rename se perdía, aunque `interaction_log` dijera `persisted`.
- **Qué se hizo:** mientras `curation.status=running`, el worker retiene los mensajes sin ack y consulta `system_state` cada 2 s; cuando la curación termina (o falla), los procesa. El gateway ya rechaza votos nuevos en `CURATING`, así que solo esperan los que estaban en la cola. Verificado contra el stack forzando `running` en `system_state`: los votos quedan `pending` y pasan a `persisted` al volver a `done`.
- **Límite:** RabbitMQ cierra el canal si un mensaje queda sin ack más de `consumer_timeout` (30 min por defecto). Una curación nueva tarda segundos con la caché del LLM, pero si alguna superara los 30 min, los mensajes retenidos se reentregan (suma una entrega contra `x-delivery-limit: 5`) y el canal robusto reconecta.

