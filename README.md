# DCIC-Flix26

Plataforma de streaming con curación de datos asistida por LLM, recomendaciones y mensajería asincrónica (Tópicos Avanzados de Desarrollo Web, DCIC-UNS).

## Ejecución

Requisitos: Docker Engine 25 o superior con Compose v2. No hace falta nada más: sin `.env`, el sistema arranca con los valores por defecto de `.env.example`.

```bash
docker compose up --build
```

La interfaz queda en <http://localhost:8080>.

- **Primer arranque (cold start):** carga el dataset en Mongo, descarga el modelo del LLM (`llama3.2:3b`, ~2 GB) y corre la curación completa. Mientras tanto el catálogo se puede navegar y un banner muestra el progreso. Las recomendaciones y los votos se habilitan solos al terminar, sin recargar la página.
- **Arranques siguientes (warm start):** con los volúmenes ya creados no se repite nada. El sistema llega a `READY` en unos 8,5 s.
- **Volver al estado inicial:** `docker compose down -v` borra los volúmenes; el próximo `up` es un cold start completo.

Variables opcionales (copiar `.env.example` a `.env`): `FRONTEND_PORT` cambia el puerto publicado, `LLM_MODEL` el modelo y `LLM_CONCURRENCY` los pedidos en paralelo a Ollama.

## Arquitectura

Diez contenedores, cada uno con una responsabilidad. MongoDB y RabbitMQ usan sus imágenes oficiales.

| Servicio | Responsabilidad |
|---|---|
| `mongo` | Dataset crudo, catálogo limpio, auditoría, estado del sistema y cachés del LLM |
| `rabbitmq` | Broker de comandos (votos) y eventos (catálogo listo, voto persistido, progreso) |
| `ollama` / `ollama-init` | LLM local; `ollama-init` descarga el modelo solo si no está en el volumen |
| `curator` | Agente de curación: diagnostica el crudo, sanea, imputa ratings con el LLM, audita y publica el catálogo limpio. Es un job: en warm start termina en un segundo |
| `ingest-worker` | Consume los votos de RabbitMQ y los persiste de forma idempotente |
| `recommender` | Entrena y sirve recomendaciones desde memoria |
| `assistant` | Traducción con el LLM |
| `gateway` | Única puerta de la interfaz: lee catálogo, estado y auditoría; publica votos; hace de proxy hacia `recommender` y `assistant` |
| `frontend` | SPA en React servida por nginx, que reenvía `/api/*` al gateway |

```mermaid
flowchart LR
    U([Navegador]) -->|HTTP :8080| FE[frontend<br/>nginx + SPA]
    FE -->|/api/*| GW[gateway]
    GW -->|catálogo, estado, auditoría| DB[(MongoDB)]
    GW -->|interaction.submit| MQ{{RabbitMQ}}
    GW -->|recomendaciones| RE[recommender]
    GW -->|traducción| AS[assistant]
    MQ --> IW[ingest-worker]
    IW -->|upsert de la reseña| DB
    IW -->|interaction.persisted| MQ
    CU[curator] -->|lee el crudo, escribe limpio y auditoría| DB
    CU -->|catalog.cleaned, curation.progress| MQ
    CU -->|imputación de ratings| OL[ollama]
    MQ -->|catalog.cleaned| RE
    RE -->|lee el catálogo, escribe su estado| DB
    AS --> OL
    AS -->|caché de traducciones| DB
    MQ -->|eventos de estado| GW
```

## Redes y mínimo privilegio

Seis redes. Cada servicio está solo en las que necesita para hablar con sus dependencias directas, y la única con puerto publicado es `edge_net`.

```mermaid
flowchart LR
    FE[frontend] --- edge((edge_net))
    edge --- GW[gateway]
    GW --- svc((svc_net))
    GW --- msg((msg_net))
    GW --- data((data_net))
    svc --- RE[recommender]
    svc --- AS[assistant]
    msg --- MQ[rabbitmq]
    msg --- IW[ingest-worker]
    msg --- CU[curator]
    msg --- RE
    data --- DB[mongo]
    data --- IW
    data --- CU
    data --- RE
    data --- AS
    llm((llm_net)) --- OL[ollama]
    llm --- OI[ollama-init]
    llm --- CU
    llm --- AS
    OL --- egress((egress_net)) --- NET([internet])
```

| Red | Tipo | Miembros | Para qué |
|---|---|---|---|
| `edge_net` | bridge, puerto 8080 | frontend, gateway | Tráfico del navegador |
| `svc_net` | interna | gateway, recommender, assistant | HTTP entre servicios |
| `msg_net` | interna | rabbitmq, gateway, ingest-worker, curator, recommender | AMQP |
| `data_net` | interna | mongo, gateway, ingest-worker, curator, recommender, assistant | Acceso a la base |
| `llm_net` | interna | ollama, ollama-init, curator, assistant | Inferencia |
| `egress_net` | bridge | ollama | Descargar el modelo la primera vez |

**Por qué el frontend no llega a Mongo.** El DNS de Docker solo resuelve contenedores con los que se comparte al menos una red. `frontend` está únicamente en `edge_net` y `mongo` únicamente en `data_net`, así que el nombre `mongo` no resuelve y tampoco hay ruta hacia su IP. Toda consulta pasa por el gateway. Las redes internas (`internal: true`) además no tienen salida a internet: el único contenedor que sale es `ollama`, y solo para bajar el modelo.

**Segunda capa, en Mongo.** Cada servicio se conecta con su propio usuario (`infra/mongo/initdb/02-create-users.sh`). El gateway solo tiene permisos de lectura, y el dataset crudo lo pueden leer únicamente el gateway y el curator. El resto tiene escritura sobre la base limpia; que cada uno escriba solo sus colecciones es una convención, no un permiso (ver `LIMITACIONES.md`).

**Verificación.** `scripts/check_network_isolation.sh` prueba desde el contenedor del frontend que `mongo` no resuelve, que `mongo:27017` no es alcanzable ni por nombre ni por IP, y que el gateway sí responde.

## Ciclo de vida: cold start y warm start

El estado vive en un documento `system_state` de Mongo, que es la fuente de verdad. Cada servicio escribe solo su sección y, al arrancar, lo lee en lugar de confiar en eventos que pudo haberse perdido. El gateway traduce ese estado a una fase visible y a feature flags, que la interfaz recibe por SSE (`/api/status/stream`):

| Fase | Cuándo | Qué se habilita |
|---|---|---|
| `CURATING` | La curación no terminó | Solo navegar: catálogo, carátulas, sinopsis y reseñas previas |
| `INDEXING` | Catálogo limpio, recomendador entrenando | Navegar y traducir |
| `READY` | Recomendador listo para el catálogo publicado | Todo |
| `DEGRADED` | El recomendador no responde | Todo; las recomendaciones caen a las más populares |

Las restricciones valen en la interfaz y en la API: un voto o una recomendación pedidos antes de tiempo responden `503 CATALOG_NOT_READY`.

**Cold start.** El initdb de Mongo carga el dataset y crea los usuarios. El curator detecta que no hay catálogo limpio y corre la curación; mientras tanto el gateway sirve el catálogo crudo con un adaptador tolerante. Al publicar, el curator emite `catalog.cleaned`, el recommender entrena y marca `ready`, y la interfaz se desbloquea sola.

**Warm start.** El curator ve la curación hecha con la misma versión de reglas y termina sin reprocesar. El recommender carga el modelo del volumen en lugar de reentrenar. Para que el arranque sea rápido, los healthchecks se repiten cada 1 s mientras el servicio arranca, y los servicios Python no esperan a que RabbitMQ esté sano: arrancan en paralelo y reintentan la conexión hasta que el broker abre.

## Mensajería

Los votos nunca van de la interfaz a la base. El gateway publica `interaction.submit` en RabbitMQ y responde `202`; el `ingest-worker` lo persiste, y la interfaz consulta `GET /api/interactions/{id}` hasta ver `persisted`.

| Exchange | Tipo | Uso |
|---|---|---|
| `dcicflix.commands` | direct | `interaction.submit` → cola `ingest.interactions` |
| `dcicflix.events` | topic | `catalog.cleaned`, `curation.progress`, `interaction.persisted` |
| `dcicflix.dlx` | direct | Mensajes inválidos o que agotaron reintentos → `ingest.interactions.dlq` |

Garantías para no perder votos:

- **Publicación confirmada.** El gateway publica con *publisher confirms* y mensajes persistentes, y responde `202` recién con el ack del broker. Si el broker no confirma, responde `503`.
- **Colas durables.** Son colas quorum, y RabbitMQ tiene `hostname` fijo y volumen propio: los mensajes sobreviven a un reinicio.
- **Ack manual.** El worker hace ack después de escribir en Mongo y de publicar `interaction.persisted`. Si muere antes, el broker reentrega.
- **Escritura idempotente.** El upsert es por `(user_id, movie_id)`: una reentrega no duplica la reseña y un mensaje viejo no pisa un voto más nuevo.
- **DLQ.** Los mensajes inválidos van directo a la DLQ; los errores transitorios, como Mongo caído, se reintentan hasta 5 entregas. El worker revisa la DLQ cada minuto y avisa en el log cuando recibe mensajes.
- **Reconexión.** Si RabbitMQ se reinicia, los servicios reconectan y vuelven a suscribirse a sus colas solos. El worker tiene healthcheck: actualiza un archivo de heartbeat mientras está conectado al broker.
- **Curación en curso.** Mientras corre una curación, el worker retiene los votos y los procesa al terminar, para que no se pierdan con el reemplazo del catálogo.

`scripts/resilience_test.py` lo prueba de punta a punta: con el `ingest-worker` detenido envía 50 votos, reinicia RabbitMQ con ellos en cola, relanza el worker y comprueba que quedan los 50 persistidos, sin duplicados ni mensajes en la DLQ. Después reinicia RabbitMQ con el worker corriendo y comprueba que los votos siguientes también se persisten.

## Verificación

Con el sistema levantado:

| Script | Qué comprueba |
|---|---|
| `scripts/smoke_test.sh` | Que todos los servicios estén sanos y los endpoints principales respondan a través de nginx (sin `--no-up`, también levanta el sistema) |
| `scripts/check_network_isolation.sh` | Que el frontend no resuelva ni alcance a Mongo y sí al gateway |
| `scripts/resilience_test.py` | Que ningún voto se pierda con el worker caído y RabbitMQ reiniciado |
| `scripts/bench_latency.py` | Latencia p95 de recomendaciones y similares, medida a través de nginx |
