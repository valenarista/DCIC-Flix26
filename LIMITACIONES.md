# Limitaciones conocidas y puntos a analizar

Cosas que el hito M0 deja a propósito o que no cumple todavía. No bloquean el trabajo de M1, pero conviene revisarlas antes de la entrega.

## Warm start de 23 s (meta: menos de 10 s)

- **Qué pasa:** con el esqueleto de M0, `docker compose down` + `up` tarda unos 23 s hasta que todos los servicios están sanos. El PLAN.md (§14) pide menos de 10 s hasta `READY`.
- **Qué se sabe:** Mongo tarda unos 7 s en estar sano en warm start y los servicios Python esperan por `depends_on` en cadena (mongo y rabbitmq, después los servicios, después el gateway y el frontend). No se midió cuánto aporta cada tramo.
- **A analizar:** medir el tiempo por servicio, evaluar el `start_period` y el `interval` de los healthchecks, y paralelizar el arranque donde la dependencia no sea real. Se mide de nuevo en M3, cuando el recommender cargue artefactos.

## Roles de Mongo por base, no por colección

- **Qué pasa:** `recommender` y `assistant` tienen el rol built-in `readWrite` sobre toda la base `dcicflix`, así que técnicamente podrían escribir en colecciones que no son suyas. Lo mismo vale para `ingest` y `curator` sobre sus bases. La separación de escritores por sección de `system_state` se respeta por convención, no por permisos.
- **Por qué quedó así:** los roles built-in se crean en el initdb sin lógica extra y el aislamiento de redes ya impide que cualquier servicio externo llegue a Mongo.
- **A analizar:** roles custom con privilegios por colección (por ejemplo `recommender` solo sobre `recommender_*` y `system_state`). Conviene hacerlo cuando cada servicio tenga definidas las colecciones que usa, en M1 o M2.
