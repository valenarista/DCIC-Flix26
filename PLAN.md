# DCIC-Flix26 — Plan de proyecto, arquitectura y división del trabajo

> Tópicos Avanzados de Desarrollo Web · DCIC-UNS · edición 2026
> **Entrega: martes 08/12/2026, 23:59 hs**
> Documento vivo · v0.1 (13/11/2026). Se modifica por Pull Request, igual que el código.

## Índice

0. [Resumen en un minuto](#0-resumen-en-un-minuto)
1. [Objetivos y mapeo con la rúbrica](#1-objetivos-y-mapeo-con-la-rúbrica)
2. [Stack y decisiones técnicas](#2-stack-y-decisiones-técnicas)
3. [Arquitectura](#3-arquitectura)
4. [Ciclo de vida: cold start vs. warm start](#4-ciclo-de-vida-cold-start-vs-warm-start)
5. [Contratos entre servicios](#5-contratos-entre-servicios)
6. [Agente de curación](#6-agente-de-curación)
7. [Motor de recomendaciones](#7-motor-de-recomendaciones)
8. [Asistente LLM: traducción y chat](#8-asistente-llm-traducción-y-chat)
9. [Frontend](#9-frontend)
10. [Estructura del repositorio](#10-estructura-del-repositorio)
11. [Convenciones y flujo de trabajo](#11-convenciones-y-flujo-de-trabajo)
12. [División del trabajo](#12-división-del-trabajo)
13. [Cronograma e hitos](#13-cronograma-e-hitos)
14. [Checklist de aceptación pre-entrega](#14-checklist-de-aceptación-pre-entrega)
15. [Riesgos y mitigaciones](#15-riesgos-y-mitigaciones)
16. [Decisiones abiertas](#16-decisiones-abiertas)

---

## 0. Resumen en un minuto

Vamos a construir diez contenedores orquestados por un único `docker-compose.yml`. Cinco ideas guían todo el diseño:

1. **El estado vive en MongoDB, los eventos solo notifican.** Un documento `system_state` dice en qué fase está el sistema (curando, indexando, listo). RabbitMQ avisa los cambios, pero cualquier servicio que arranca lee el estado y sabe qué hacer. Así el warm start sale “gratis”: si el estado dice *saneado*, nadie rehace nada.
2. **El agente nunca pisa los datos crudos.** Lee la base cruda que carga la cátedra, escribe un catálogo limpio aparte y al final conmuta el “catálogo activo”. Mientras tanto el frontend navega el crudo sin romperse, y la auditoría puede mostrar el antes y el después.
3. **El recomendador precomputa todo.** Las recomendaciones por usuario y las similares por película se calculan al entrenar; un request HTTP es una búsqueda en un diccionario en memoria (objetivo: p95 < 20 ms dentro del servicio, < 100 ms medido desde el navegador).
4. **LLM local con Ollama.** Los docentes solo ejecutan `docker compose up --build`: no podemos depender de API keys. Dejamos un proveedor externo como opción por `.env`, nunca como requisito.
5. **División vertical por dominio.** Cada integrante es dueño de un criterio grande de la rúbrica de punta a punta: su servicio, su parte de la UI, sus tests y su sección del README.

---

## 1. Objetivos y mapeo con la rúbrica

| Criterio | Peso | Responsable principal | Cómo lo cubrimos |
|---|---|---|---|
| Orquestación y redes en Docker | 20 % | C | Compose con healthchecks y `depends_on` por condición; seis redes con mínimo privilegio; frontend sin ruta ni DNS hacia Mongo; máquina de estados cold/warm con feature flags que el frontend respeta. |
| Agente de limpieza + LLM | 25 % | A | Pipeline determinista ordenado (§6), imputación de ratings con LLM y **calibración medida** contra reseñas con rating conocido, auditoría completa visible en `/audit`. |
| Motor de recomendaciones | 25 % | B | Híbrido de dos etapas (contenido + SVD + popularidad bayesiana) justificado por la dispersión real del dataset, todo precomputado, evaluación offline comparando baselines. |
| Frontend, UX y LLM en la UI | 20 % | C (núcleo), A (traducción), B (chat) | SPA responsiva con catálogo, ficha, reseñas, selector de usuario y voto+reseña; banner de estado; traducción multilingüe y chat cinéfilo con RAG. |
| Mensajería asincrónica | 5 % | C | Publisher confirms, mensajes persistentes, ack manual después de escribir, upsert idempotente, DLQ y prueba de “cero pérdida”. |
| Calidad y consistencia del código | 5 % | Todos | Un solo lenguaje de backend, paquete `shared/`, plantilla común por servicio, `AGENTS.md` para que los asistentes de IA de los tres escriban igual, review obligatorio. |

---

## 2. Stack y decisiones técnicas

| Capa | Decisión | Por qué | Alternativa descartada |
|---|---|---|---|
| Backend | **Python 3.12** en todos los servicios (3.11 si `scikit-surprise` lo exige; verificar en semana 0) | El agente y el recomendador necesitan el ecosistema de datos; un solo lenguaje evita estilos dispares entre microservicios (criterio de calidad). | Gateway en Node: suma un segundo ecosistema, lockfiles y convenciones. |
| API | FastAPI + Pydantic v2 + Uvicorn | Validación por esquema, OpenAPI automático (sirve de contrato), async nativo para SSE. | Flask: sin async ni validación integrada. |
| Driver Mongo | API async de PyMongo (`AsyncMongoClient`) | Motor está deprecado a favor de la API async oficial de PyMongo. | Motor. |
| AMQP | `aio-pika` | Async, publisher confirms, reconexión robusta. | `pika` (sincrónico). |
| Recomendador | numpy, scipy, scikit-learn, `scikit-surprise`; opcional `fastembed` (embeddings ONNX, sin PyTorch) | Cubre TF-IDF, SVD y vecinos sin imágenes gigantes. | `sentence-transformers`: arrastra PyTorch (~1 GB más de imagen). |
| LLM | Ollama (imagen oficial) + modelo chico instruct; cliente propio sobre la API compatible con OpenAI | Cero configuración para los docentes; el mismo cliente sirve para un proveedor externo opcional cambiando `LLM_BASE_URL`. | API externa obligatoria: exige que los docentes carguen una key (paso manual). |
| Frontend | React + Vite + TypeScript + Tailwind + TanStack Query + React Router, servido por nginx | SPA estática, build reproducible, nginx también hace de reverse proxy hacia el gateway. | Next.js con SSR: más piezas móviles sin beneficio claro acá. |
| Dependencias | `uv` con lockfile por servicio | Builds rápidos y reproducibles. | `pip` sin lock. |
| Calidad | `ruff` (lint + format), `pytest`, ESLint + Prettier, `pre-commit`, `deptry` (deps Python sin usar), `knip` (código y deps JS sin usar) | Detectar código muerto y dependencias superfluas antes de que lo haga la cátedra. | — |

Todas las imágenes de Docker Hub van con **versión fijada** (nada de `latest` en la entrega).

---

## 3. Arquitectura

### 3.1 Servicios

| # | Servicio | Responsabilidad | Tecnología | Redes | Ciclo de vida |
|---|---|---|---|---|---|
| 1 | `mongo` | Persistencia: dataset crudo, catálogo limpio, auditoría, estado, cachés LLM | `mongo:7.0.48` oficial | `data_net` | Permanente |
| 2 | `rabbitmq` | Broker de comandos y eventos | `rabbitmq:4.1.7` oficial (sin management) | `msg_net` | Permanente |
| 3 | `ollama` | Inferencia LLM local | `ollama/ollama` oficial | `llm_net`, `egress_net` | Permanente |
| 4 | `ollama-init` | Descarga el modelo solo si no está en el volumen | `ollama/ollama` oficial | `llm_net` | One-shot |
| 5 | `curator` | Agente de curación: diagnóstico, saneamiento, imputación LLM, auditoría, señal de datos listos | Python | `data_net`, `msg_net`, `llm_net` | Job: termina al finalizar; en warm start sale en ~1 s |
| 6 | `ingest-worker` | Consume interacciones de RabbitMQ y las persiste de forma idempotente | Python | `data_net`, `msg_net` | Permanente |
| 7 | `recommender` | Entrena, precomputa y sirve recomendaciones desde memoria | Python | `data_net`, `msg_net`, `svc_net` | Permanente |
| 8 | `assistant` | Traducción y chat cinéfilo (RAG sobre el catálogo) | Python | `data_net`, `svc_net`, `llm_net` | Permanente |
| 9 | `gateway` | BFF: única puerta del frontend. Lee catálogo, estado y auditoría; publica interacciones; hace de proxy hacia recommender y assistant | Python | `edge_net`, `svc_net`, `msg_net`, `data_net` | Permanente |
| 10 | `frontend` | SPA + nginx (reverse proxy `/api/*` → gateway) | build Node + `nginxinc/nginx-unprivileged` (sin root) | `edge_net` | Permanente |

### 3.2 Diagrama de componentes

```mermaid
flowchart LR
    U([Navegador]) -->|HTTP :8080| FE[frontend<br/>nginx + SPA React]
    FE -->|proxy /api/*| GW[gateway<br/>FastAPI BFF]
    GW -->|catálogo, estado, auditoría| DB[(MongoDB)]
    GW -->|publica interaction.submit| MQ{{RabbitMQ}}
    GW -->|HTTP recomendaciones| RE[recommender]
    GW -->|HTTP traducción y chat| AS[assistant]
    MQ -->|entrega comando| IW[ingest-worker]
    IW -->|upsert de reseña| DB
    IW -->|interaction.persisted| MQ
    CU[curator<br/>agente de curación] -->|lee crudo, escribe limpio y auditoría| DB
    CU -->|catalog.cleaned, curation.progress| MQ
    CU -->|imputación de ratings| OL[ollama<br/>LLM local]
    MQ -->|catalog.cleaned, interaction.persisted| RE
    RE -->|lee catálogo limpio, escribe estado| DB
    RE -->|recommender.ready| MQ
    AS -->|catálogo y caché LLM| DB
    AS --> OL
    AS -->|búsqueda en índice| RE
    MQ -->|eventos de estado| GW
```

### 3.3 Redes y mínimo privilegio

| Red | Tipo | Miembros | Propósito |
|---|---|---|---|
| `edge_net` | bridge (la única con puerto publicado) | frontend, gateway | Tráfico que viene del navegador |
| `svc_net` | `internal: true` | gateway, recommender, assistant | HTTP síncrono interno |
| `msg_net` | `internal: true` | rabbitmq, gateway, ingest-worker, curator, recommender | AMQP |
| `data_net` | `internal: true` | mongo, gateway, ingest-worker, curator, recommender, assistant | Acceso a la base |
| `llm_net` | `internal: true` | ollama, ollama-init, curator, assistant | Inferencia |
| `egress_net` | bridge | ollama | Salida a internet solo para bajar el modelo la primera vez |

**Por qué el frontend no puede llegar a Mongo:** el DNS embebido de Docker solo resuelve nombres de contenedores con los que se comparte al menos una red. `frontend` está únicamente en `edge_net` y `mongo` únicamente en `data_net`, así que `mongo` no resuelve y tampoco hay ruta IP. Las redes `internal: true` además no tienen salida a internet ni permiten publicar puertos. Como segunda capa, cada servicio se conecta a Mongo con **su propio usuario** y solo los roles que necesita (el gateway, por ejemplo, solo lee).

Verificación automatizada en `scripts/check_network_isolation.sh` (adaptar a las herramientas que traiga la imagen de nginx):

```sh
docker compose exec frontend nslookup mongo           # debe fallar
docker compose exec frontend wget -T 2 -q mongo:27017  # debe fallar
docker compose exec frontend wget -q -O- http://gateway:8000/health  # debe responder
```

### 3.4 Volúmenes

| Volumen | Montaje | Para qué |
|---|---|---|
| `mongo-data` | `/data/db` | Define cold vs. warm start: el initdb de Mongo solo corre si está vacío |
| `rabbitmq-data` | `/var/lib/rabbitmq` | Mensajes persistentes sobreviven reinicios (requiere `hostname` fijo, ver §4.6) |
| `ollama-models` | `/root/.ollama` | El modelo se descarga una sola vez |
| `recommender-models` | `/models` | Artefactos entrenados versionados: warm start en segundos. **No existe en M0**: lo agrega B en M1 junto con el entrenamiento |

`docker compose down -v` borra todo y vuelve a un cold start completo (incluida la descarga del modelo). Para resetear solo los datos durante el desarrollo: `docker volume rm dcicflix26_mongo-data dcicflix26_recommender-models`.

### 3.5 Esqueleto de `docker-compose.yml`

Es un punto de partida para la semana 0, no la versión final. Las credenciales por defecto son de desarrollo y se pueden sobrescribir con un `.env` (opcional, ignorado por git).

> **Diferencias del `docker-compose.yml` real de M0 respecto de este esqueleto:** el `recommender` no monta `recommender-models` y ni `curator` ni `assistant` reciben variables `LLM_*` (se agregan en el hito que las usa: M1 para `shared/llm.py`). El `assistant` solo usa `LOG_LEVEL` y `MONGO_URI`.

```yaml
name: dcicflix26

x-backend-env: &backend-env
  LOG_LEVEL: ${LOG_LEVEL:-INFO}
  RABBITMQ_URL: amqp://${RABBITMQ_USER:-dcicflix}:${RABBITMQ_PASSWORD:-dcicflix}@rabbitmq:5672/

x-python-healthcheck: &python-healthcheck
  test: ["CMD", "python", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:8000/health', timeout=2)"]
  interval: 5s
  timeout: 3s
  retries: 20

services:
  mongo:
    image: mongo:7.0.48
    environment:
      MONGO_INITDB_ROOT_USERNAME: ${MONGO_ROOT_USER:-root}
      MONGO_INITDB_ROOT_PASSWORD: ${MONGO_ROOT_PASSWORD:-dcicflix-root}
    volumes:
      - mongo-data:/data/db
      - ./dataset:/docker-entrypoint-initdb.d:ro   # a confirmar al inspeccionar dataset/ (D5)
    networks: [data_net]
    healthcheck:
      # Conectar por hostname evita dar "healthy" con el mongod temporal del initdb,
      # que escucha solo en localhost. Verificar este comportamiento en semana 0.
      test: ["CMD-SHELL", "mongosh --quiet --host $$(hostname) --eval 'db.adminCommand({ping: 1}).ok' | grep -q 1"]
      interval: 5s
      timeout: 5s
      retries: 60
      start_period: 120s

  rabbitmq:
    image: rabbitmq:4.1.7
    hostname: rabbitmq   # el nombre de nodo define el directorio de datos
    environment:
      RABBITMQ_DEFAULT_USER: ${RABBITMQ_USER:-dcicflix}
      RABBITMQ_DEFAULT_PASS: ${RABBITMQ_PASSWORD:-dcicflix}
    volumes: [rabbitmq-data:/var/lib/rabbitmq]
    networks: [msg_net]
    healthcheck:
      test: ["CMD", "rabbitmq-diagnostics", "-q", "check_port_connectivity"]
      interval: 5s
      timeout: 10s
      retries: 30

  ollama:
    image: ollama/ollama:latest   # fijar versión exacta en semana 0
    volumes: [ollama-models:/root/.ollama]
    networks: [llm_net, egress_net]
    healthcheck:
      test: ["CMD", "ollama", "list"]
      interval: 5s
      timeout: 5s
      retries: 30

  ollama-init:
    image: ollama/ollama:latest   # misma versión que ollama
    entrypoint: ["/bin/sh", "/init/pull-model.sh"]
    environment:
      OLLAMA_HOST: http://ollama:11434
      LLM_MODEL: ${LLM_MODEL:-qwen2.5:3b}
    volumes: [./infra/ollama:/init:ro]
    networks: [llm_net]
    depends_on:
      ollama: { condition: service_healthy }
    restart: "no"

  curator:
    build: { context: ./services/curator, additional_contexts: { shared: ./shared } }
    environment:
      <<: *backend-env
      MONGO_URI: mongodb://curator:${MONGO_CURATOR_PASSWORD:-curator}@mongo:27017/?authSource=admin
      LLM_BASE_URL: ${LLM_BASE_URL:-http://ollama:11434}
      LLM_MODEL: ${LLM_MODEL:-qwen2.5:3b}
    networks: [data_net, msg_net, llm_net]
    depends_on:
      mongo: { condition: service_healthy }
      rabbitmq: { condition: service_healthy }
    restart: on-failure   # job: exit 0 al terminar; si falla, reanuda

  ingest-worker:
    build: { context: ./services/ingest-worker, additional_contexts: { shared: ./shared } }
    environment:
      <<: *backend-env
      MONGO_URI: mongodb://ingest:${MONGO_INGEST_PASSWORD:-ingest}@mongo:27017/?authSource=admin
    networks: [data_net, msg_net]
    depends_on:
      mongo: { condition: service_healthy }
      rabbitmq: { condition: service_healthy }
    restart: unless-stopped

  recommender:
    build: { context: ./services/recommender, additional_contexts: { shared: ./shared } }
    environment:
      <<: *backend-env
      MONGO_URI: mongodb://recommender:${MONGO_RECOMMENDER_PASSWORD:-recommender}@mongo:27017/?authSource=admin
    volumes: [recommender-models:/models]
    networks: [data_net, msg_net, svc_net]
    depends_on:
      mongo: { condition: service_healthy }
      rabbitmq: { condition: service_healthy }
    healthcheck: *python-healthcheck
    restart: unless-stopped

  assistant:
    build: { context: ./services/assistant, additional_contexts: { shared: ./shared } }
    environment:
      <<: *backend-env
      MONGO_URI: mongodb://assistant:${MONGO_ASSISTANT_PASSWORD:-assistant}@mongo:27017/?authSource=admin
      LLM_BASE_URL: ${LLM_BASE_URL:-http://ollama:11434}
      LLM_MODEL: ${LLM_MODEL:-qwen2.5:3b}
      RECOMMENDER_URL: http://recommender:8000
    networks: [data_net, svc_net, llm_net]
    depends_on:
      mongo: { condition: service_healthy }
    healthcheck: *python-healthcheck
    restart: unless-stopped

  gateway:
    build: { context: ./services/gateway, additional_contexts: { shared: ./shared } }
    environment:
      <<: *backend-env
      MONGO_URI: mongodb://gateway:${MONGO_GATEWAY_PASSWORD:-gateway}@mongo:27017/?authSource=admin
      RECOMMENDER_URL: http://recommender:8000
      ASSISTANT_URL: http://assistant:8000
    networks: [edge_net, svc_net, msg_net, data_net]
    depends_on:   # no depende de recommender ni assistant: debe arrancar igual y degradar
      mongo: { condition: service_healthy }
      rabbitmq: { condition: service_healthy }
    healthcheck: *python-healthcheck
    restart: unless-stopped

  frontend:
    build: ./frontend
    ports: ["${FRONTEND_PORT:-8080}:80"]
    networks: [edge_net]
    depends_on:
      gateway: { condition: service_healthy }
    restart: unless-stopped

networks:
  edge_net: {}
  svc_net: { internal: true }
  msg_net: { internal: true }
  data_net: { internal: true }
  llm_net: { internal: true }
  egress_net: {}

volumes:
  mongo-data:
  rabbitmq-data:
  ollama-models:
  recommender-models:
```

`infra/ollama/pull-model.sh`:

```sh
#!/bin/sh
set -e
if ollama list | awk 'NR>1 {print $1}' | grep -qx "$LLM_MODEL"; then
  echo "Modelo $LLM_MODEL ya presente en el volumen"
else
  ollama pull "$LLM_MODEL"
fi
```

---

## 4. Ciclo de vida: cold start vs. warm start

### 4.1 Principio de diseño

Los eventos de RabbitMQ son **notificaciones**, no la fuente de verdad. Si el estado viviera solo en eventos, un servicio que arranca tarde (o reinicia) no sabría en qué fase está el sistema. Por eso:

- La verdad está en `dcicflix.system_state` (durable, en el volumen de Mongo).
- Cada campo tiene **un único escritor**, lo que evita condiciones de carrera.
- Al arrancar, todo servicio primero declara la topología de RabbitMQ y se suscribe, y **después** lee el estado. Así no importa en qué orden ocurran el evento y la lectura: no se pierde ninguna transición.

### 4.2 Documento `system_state`

```json
{
  "_id": "pipeline",
  "curation": {
    "status": "running",
    "rules_version": 3,
    "run_id": "cur-20261120-1800",
    "step": "llm_rating_imputation",
    "progress": { "done": 312, "total": 480 },
    "started_at": "2026-11-20T18:00:04Z",
    "finished_at": null
  },
  "catalog": { "active": "raw", "version": null },
  "recommender": {
    "status": "waiting",
    "model_version": null,
    "catalog_version": null,
    "trained_at": null
  }
}
```

| Campo | Único escritor | Valores |
|---|---|---|
| `curation.*` | curator | `pending`, `running`, `done`, `failed` |
| `catalog.*` | curator | `active`: `raw` / `clean`; `version` = `run_id` de la curación vigente |
| `recommender.*` | recommender | `waiting`, `training`, `ready` |

`rules_version` es una constante en el código del curator: si cambiamos las reglas durante el desarrollo, subirla fuerza una nueva curación.

### 4.3 Fases visibles y feature flags

El gateway traduce el estado en una fase y en flags. El frontend **solo lee flags**; no conoce la lógica.

```mermaid
stateDiagram-v2
    [*] --> CURATING: volumen vacío o curación pendiente
    [*] --> INDEXING: curación hecha, falta modelo
    [*] --> READY: warm start, curación y modelo vigentes
    CURATING --> INDEXING: catalog.cleaned
    INDEXING --> READY: recommender.ready
    READY --> DEGRADED: recommender no responde
    DEGRADED --> READY: recommender responde
```

```json
GET /api/status
{
  "phase": "CURATING",
  "message": "Infiriendo calificaciones con LLM (312/480)",
  "curation": { "status": "running", "step": "llm_rating_imputation", "progress": 0.65 },
  "recommender": { "status": "waiting" },
  "features": {
    "browse": true,
    "recommendations": false,
    "interactions": false,
    "translation": false,
    "chat": false
  }
}
```

| Fase | Navegar y leer | Recomendaciones | Votar / reseñar | Traducción | Chat | `/audit` |
|---|---|---|---|---|---|---|
| `CURATING` | Sí, sobre el catálogo crudo (filtros best-effort) | Bloqueado | Bloqueado | Bloqueado (el LLM está ocupado curando) | Bloqueado | Progreso en vivo |
| `INDEXING` | Sí, catálogo limpio | Bloqueado (“entrenando”) | Bloqueado | Sí | Bloqueado | Completo |
| `READY` | Sí | Sí | Sí | Sí | Sí | Completo |
| `DEGRADED` | Sí | Fallback a populares | Sí (va a la cola) | Según assistant | Según assistant | Completo |

> **Estado en M0:** el gateway deriva solo `CURATING`, `INDEXING` y `READY`. `DEGRADED` (sondeo del `/ready` del recommender y fallback a populares) llega con el gateway real en M1.

La restricción se aplica en **dos capas**: la UI deshabilita, y el gateway rechaza con `503` + `Retry-After` y código `CATALOG_NOT_READY` aunque alguien llame la API a mano.

### 4.4 Secuencia del arranque en frío

```mermaid
sequenceDiagram
    autonumber
    participant M as MongoDB
    participant C as curator
    participant Q as RabbitMQ
    participant R as recommender
    participant G as gateway
    participant F as frontend
    M->>M: initdb carga el dataset crudo (solo con volumen vacío)
    C->>M: lee system_state
    Note over C: curación pendiente, arranca diagnóstico y saneamiento
    F->>G: GET /api/status
    G-->>F: phase=CURATING, sin recs ni votos
    C->>M: progreso en system_state y curation.progress
    C->>M: escribe colecciones limpias y audit_events
    C->>M: catalog.active=clean, curation.status=done
    C->>Q: catalog.cleaned
    Q->>R: catalog.cleaned
    Q->>G: catalog.cleaned
    G-->>F: SSE phase=INDEXING
    R->>R: entrena y precomputa índices
    R->>M: recommender.status=ready
    R->>Q: recommender.ready
    Q->>G: recommender.ready
    G-->>F: SSE phase=READY, se desbloquea todo sin recargar
```

### 4.5 Arranque en caliente

- **mongo**: el volumen existe, el initdb no corre.
- **curator**: lee `curation.status=done` con el mismo `rules_version`, loguea “catálogo ya saneado” y termina con exit 0.
- **recommender**: `catalog.version` coincide con un artefacto en `/models`, lo carga (segundos), marca `ready`. Si el artefacto falta, reentrena en background y la fase es `INDEXING` mientras tanto.
- **gateway**: considera `READY` cuando el estado dice `ready` **y** el `/ready` HTTP del recomendador responde (no confía en un flag viejo de la corrida anterior).
- **ollama-init**: encuentra el modelo en el volumen y termina sin conectarse a internet.

### 4.6 Orden de arranque y trampas conocidas

| Trampa | Síntoma | Solución |
|---|---|---|
| El initdb de Mongo levanta un `mongod` temporal solo en localhost | El healthcheck da “healthy” antes de tiempo y los servicios fallan al conectar | Healthcheck por `$(hostname)` (a verificar) + reintentos con backoff en `shared/mongo.py` |
| Scripts de `/docker-entrypoint-initdb.d` corren en orden alfabético y montar un archivo adentro de un directorio bind-montado crea un archivo vacío en el host | Usuarios por servicio sin crear, o basura en `dataset/` | Depende del contenido de `dataset/` (D5). Opción preferida: montar `dataset/` en `/dataset` y un directorio propio en initdb que ejecute los scripts de la cátedra y luego cree usuarios |
| RabbitMQ sin `hostname` fijo | En el warm start desaparecen colas y mensajes (el nodo cambia de nombre) | `hostname: rabbitmq` |
| Se publica un evento antes de que exista la cola del consumidor | Evento perdido en el cold start | `declare_topology()` en `shared/messaging.py`, llamado por **todos** los servicios al arrancar (idempotente) |
| nginx resuelve los upstreams al iniciar | `host not found in upstream` o IP vieja si el gateway se recrea | `resolver 127.0.0.11 valid=10s` con variable en `proxy_pass`; así el frontend puede arrancar sin esperar a que el gateway esté sano |
| `mongo:8.x` en un host con kernel Linux >= 6.19 (por ejemplo Ubuntu 26.04) | `mongod` aborta al iniciar con "known incompatibility" (SERVER-121912) y no levanta nada | Fijar `mongo:7.0.48` en compose y CI; subir a 8.x solo cuando MongoDB publique la corrección |
| Imágenes `python:*-slim` sin `curl` | Healthcheck roto | Healthcheck con `python -c` (ver esqueleto) |
| `$` en `docker-compose.yml` | Error de interpolación | Escapar como `$$` |
| Archivo `docker-compose.override.yml` | Compose lo carga solo y los docentes ejecutarían otra cosa | Para desarrollo usar `docker-compose.dev.yml` con `-f` explícito |
| SSE detrás de nginx | El navegador recibe todo de golpe al final | `proxy_buffering off` en `/api/` |
| Primera descarga del modelo | El cold start depende de internet y del tamaño del modelo | El curator no espera a `ollama-init`: corre las reglas deterministas y recién espera al modelo antes del paso LLM |

---

## 5. Contratos entre servicios

Los contratos se escriben **antes** que la implementación (semana 0) para que los tres podamos trabajar en paralelo contra stubs. Viven en código: modelos Pydantic en `shared/dcicflix_shared/contracts/` y el OpenAPI que genera FastAPI.

### 5.1 API pública del gateway

Formato de error único: `{"error": {"code": "CATALOG_NOT_READY", "message": "..."}}`. Cada request recibe un `X-Request-ID` que se propaga a logs y mensajes.

| Método | Ruta | Descripción | Fase mínima |
|---|---|---|---|
| GET | `/api/status` | Fase actual y feature flags | Siempre |
| GET | `/api/status/stream` | SSE con cambios de fase y progreso | Siempre |
| GET | `/api/movies` | Listado paginado: `q`, `genre`, `year_from`, `year_to`, `sort`, `page`, `size` | Siempre |
| GET | `/api/genres` | Géneros disponibles | Siempre |
| GET | `/api/movies/{id}` | Ficha completa; el id de un duplicado fusionado devuelve la película canónica | Siempre |
| GET | `/api/movies/{id}/reviews?user_id=` | Reseñas paginadas; con `user_id`, solo la de ese usuario | Siempre |
| GET | `/api/users?q=&limit=` | Búsqueda de usuarios con cantidad de reseñas (20 por defecto, máx. 100) | Siempre |
| GET | `/api/users/{id}/reviews` | Historial del usuario | Siempre |
| POST | `/api/interactions` | Voto + reseña. Responde `202 {interaction_id}` | `READY` |
| GET | `/api/interactions/{id}` | `pending`, `persisted` o `rejected` | `READY` |
| GET | `/api/recommendations/users/{id}?k=` | “Recomendadas para vos” | `READY` |
| GET | `/api/recommendations/movies/{id}/similar?k=` | “Películas similares” | `READY` |
| GET | `/api/audit/summary` | Métricas macro, calibración del LLM | Siempre |
| GET | `/api/audit/events` | Detalle filtrable: `rule`, `entity`, `q`, `page` | Siempre |
| POST | `/api/translate` | `{items: [{key, text}], target_lang}` | `INDEXING` |
| POST | `/api/chat` | Respuesta en streaming (SSE) | `READY` |

APIs internas (no expuestas al navegador):

- **recommender**: `GET /recommendations/users/{id}`, `GET /similar/{movie_id}`, `GET /search?q=&k=`, `GET /model`, `GET /health`, `GET /ready`.
- **assistant**: `POST /translate`, `POST /chat`, `GET /health`.

### 5.2 Mensajería (RabbitMQ)

| Exchange | Tipo | Semántica |
|---|---|---|
| `dcicflix.commands` | direct | Intenciones que un único consumidor debe ejecutar |
| `dcicflix.events` | topic | Hechos ya ocurridos; cualquiera puede suscribirse |
| `dcicflix.dlx` | direct | Mensajes inválidos o que agotaron reintentos |

| Cola | Tipo | Binding | Consumidor | Notas |
|---|---|---|---|---|
| `ingest.interactions` | quorum, durable | commands / `interaction.submit` | ingest-worker | `x-delivery-limit: 5`, dead-letter a `dcicflix.dlx` |
| `ingest.interactions.dlq` | quorum, durable | dlx / `interaction.submit` | — | Inspección; se cuenta en logs y métricas |
| `recommender.catalog` | quorum, durable | events / `catalog.cleaned` | recommender | Si el recomendador estaba caído, el evento lo espera |
| `recommender.interactions` | quorum, durable | events / `interaction.persisted` | recommender | Actualización incremental |
| `gateway.status.<instancia>` | clásica, exclusiva, auto-delete | events / `catalog.#`, `curation.#`, `recommender.#` | gateway | Alimenta el SSE. `declare_topology()` no la declara: cada instancia del gateway la crea al implementar el SSE real (M1) |

**Sobre de mensaje** (igual para comandos y eventos):

```json
{
  "message_id": "6f1c2a9e-0d1b-4c1f-9a77-3b2b5d8e9f10",
  "type": "interaction.submit",
  "schema_version": 1,
  "occurred_at": "2026-11-24T18:31:02Z",
  "producer": "gateway",
  "correlation_id": "req-8b1d…",
  "payload": {
    "interaction_id": "6f1c2a9e-0d1b-4c1f-9a77-3b2b5d8e9f10",
    "user_id": "usr_0042",
    "movie_id": "573a1390f29313caabcd4135",
    "rating": 4,
    "text": "Gran película, el final me sorprendió."
  }
}
```

| `type` | Productor | Payload |
|---|---|---|
| `interaction.submit` | gateway | `interaction_id`, `user_id`, `movie_id`, `rating`, `text` |
| `interaction.persisted` | ingest-worker | `interaction_id`, `user_id`, `movie_id`, `rating`, `op` (`created`/`updated`) |
| `curation.progress` | curator | `run_id`, `step`, `done`, `total` |
| `catalog.cleaned` | curator | `run_id`, `catalog_version`, `counts` |
| `recommender.ready` | recommender | `model_version`, `catalog_version`, `trained_at`, `metrics` |

**Garantías para “sin pérdida de mensajes”:**

1. El gateway publica con *publisher confirms* y `delivery_mode=2`; recién con el ack del broker responde `202`. Si el broker no confirma, responde `503`.
2. El worker usa `prefetch` acotado y **ack manual después de escribir** en Mongo y publicar `interaction.persisted`.
3. La escritura es un **upsert idempotente** por `(user_id, movie_id)` que guarda `interaction_id`: una redelivery no duplica nada. Solo pisa el voto existente si `occurred_at` es más nuevo, así un mensaje viejo redelivered no revierte un voto posterior.
4. Errores de validación van directo a la DLQ; errores transitorios (Mongo caído) se reintentan hasta el `delivery-limit`.
5. El worker registra cada resultado en `interaction_log` (`persisted` / `rejected` con motivo); de ahí lee el gateway para `GET /api/interactions/{id}`.

```mermaid
sequenceDiagram
    autonumber
    participant F as frontend
    participant G as gateway
    participant Q as RabbitMQ
    participant W as ingest-worker
    participant M as MongoDB
    participant R as recommender
    F->>G: POST /api/interactions
    G->>G: valida esquema y fase READY
    G->>Q: publish interaction.submit, persistente
    Q-->>G: confirm del broker
    G-->>F: 202 Accepted con interaction_id
    Q->>W: entrega
    W->>M: upsert idempotente por user_id y movie_id
    W->>Q: publish interaction.persisted
    W->>Q: ack manual
    Q->>R: interaction.persisted
    R->>R: recalcula recs del usuario en segundo plano
    F->>G: GET /api/interactions/id
    G-->>F: status=persisted
```

### 5.3 Modelo de datos (MongoDB)

| Base.colección | Escribe | Lee | Contenido |
|---|---|---|---|
| `<raw>.movies`, `<raw>.reviews` | initdb (scripts de la cátedra) | curator; gateway solo en `CURATING` | Dataset crudo, **nunca se modifica** |
| `dcicflix.movies` | curator | gateway, recommender, assistant | Catálogo limpio |
| `dcicflix.reviews` | curator (semilla), ingest-worker (nuevas) | gateway, recommender | Reseñas limpias y nuevas |
| `dcicflix.interaction_log` | ingest-worker | gateway | Resultado de cada interacción enviada |
| `dcicflix.system_state` | curator, recommender (campos disjuntos) | todos | Estado del pipeline |
| `dcicflix.audit_runs` | curator | gateway | Una corrida: diagnóstico (antes), contadores por regla, postcondiciones (después), calibración LLM, tiempos |
| `dcicflix.audit_events` | curator | gateway | Un documento por anomalía corregida |
| `dcicflix.llm_cache` | curator, assistant | curator, assistant | Respuestas LLM por hash de (tarea, modelo, versión de prompt, entrada) |

`<raw>` es la base que creen los scripts de la cátedra (`peliculas-proyectos`). En las colecciones limpias los ids se guardan como strings hexadecimales (el mismo valor del ObjectId crudo), igual que viajan por la API y los mensajes. El contrato vive en `shared/dcicflix_shared/contracts/documents.py`; estos son ejemplos de documentos limpios:

```json
// dcicflix.movies
{
  "_id": "573a1390f29313caabcd4135",
  "title": "The Great Train Robbery",
  "year": 1903,
  "runtime": 11,
  "genres": ["Short", "Western"],
  "directors": ["Edwin S. Porter"],
  "writers": [],
  "cast": ["A.C. Abadie", "Gilbert M. 'Broncho Billy' Anderson"],
  "countries": ["USA"],
  "languages": ["English"],
  "rated": "TV-G",
  "plot": "A group of bandits stage a brazen train hold-up...",
  "fullplot": "Among the earliest existing films in American cinema...",
  "poster": "https://...",
  "released": { "$date": "1903-12-01T00:00:00Z" },
  "imdb": { "rating": 7.4, "votes": 9847, "id": 439 },
  "awards": { "wins": 1, "nominations": 0, "text": "1 win." },
  "merged_from": []
}

// dcicflix.reviews
{
  "_id": "5a9427648b0beebeb69579e7",
  "user_id": "usr_0042",
  "user_name": "Leo Roberts",        // el email del crudo no pasa al catálogo limpio
  "movie_id": "573a1390f29313caabcd4135",
  "rating": 4,                       // null solo si L01 no pudo resolverla
  "rating_source": "original",      // original | llm | user | null (junto con rating)
  "text": "A landmark of early cinema...",  // null si era basura y se conservó el voto (D4)
  "date": { "$date": "2012-03-26T23:20:16Z" },
  "source": "seed",                  // seed | user
  "interaction_id": null
}
```

Índices: `movies` (texto sobre `title`, `genres`, `year`, `imdb.rating`); `reviews` (**único** `{user_id, movie_id}`, `{movie_id, date: -1}`, `{user_id}`); `audit_events` (`{run_id, rule}`, `{entity_id}`).

---

## 6. Agente de curación

### 6.1 Pipeline y por qué importa el orden

Lee de `<raw>`, escribe en colecciones `*_staging` y al final las renombra a `movies`/`reviews`. Un fallo a mitad de camino nunca deja un catálogo limpio “a medias”.

0. **Arranque.** Si `curation.status=done` y `rules_version` coincide, termina.
1. **Diagnóstico.** Recorre el crudo y cuenta anomalías por regla → `audit_runs.diagnosis` (el “antes”). Es a la vez el análisis exploratorio: no hay notebooks sueltos ni código muerto.
2. **Normalización de películas** (M01–M06), por lotes de 1.000.
3. **Deduplicación** (M07). *Después* de normalizar: si no, `" The Matrix "` y `"The Matrix"` no coinciden. Produce un mapa `id_duplicado → id_canónico`.
4. **Normalización y remapeo de reseñas** (R01, R02, R06). El remapeo va *antes* de buscar huérfanas: de lo contrario borraríamos reseñas válidas que apuntaban a una copia duplicada, y eso rompe integridad referencial (criterio “insuficiente” de la rúbrica).
5. **Huérfanas** (R03).
6. **Comentarios basura** (R04): se clasifican primero para que la resolución de duplicados pueda preferir el voto con texto válido.
7. **Votos duplicados** (R05). *Después* del remapeo: dos votos del mismo usuario a dos copias de la misma película recién chocan ahí.
8. **Imputación con LLM** (L01). Al final, solo sobre reseñas sobrevivientes, para no gastar inferencia en lo que se iba a borrar.
9. **Validación final.** Esquemas Pydantic sobre cada documento, integridad referencial (0 huérfanas), unicidad `(user_id, movie_id)`, tipos y rangos → `audit_runs.postconditions` (el “después”). Además se vuelven a correr los detectores del diagnóstico sobre los documentos ya tratados, antes de convertirlos a la forma final y escribirlos en `*_staging`. Cada regla tiene un solo detector, junto a su tratamiento, y lo usan el diagnóstico y esta validación, así que “detectadas” y “saneadas” en `/audit` siempre se pueden comparar. Dos condiciones:
   - Los detectores **se suman** a las validaciones de arriba, no las reemplazan: un detector con un error dejaría pasar la anomalía en el “antes” y en el “después”. Pydantic, la integridad referencial y la unicidad son las comprobaciones independientes, y lo que fallen sin un detector que lo explique va a `UNCLASSIFIED`.
   - Las reglas que solo marcan sin corregir (R07, R01 ambiguas, L01 sin resolver, M02 sin año recuperable) no dan 0 en el “después”: `/audit` las muestra como **marcadas**, separadas de las corregidas y con el motivo.

   Un test recorre el dataset entero por el pipeline y exige 0 en cada detector, salvo las marcadas.
10. **Publicación.** Índices, rename de staging, `catalog.active=clean`, `curation.status=done`, evento `catalog.cleaned`.
11. **Calibración del LLM** (después de la señal, para no demorar el desbloqueo; ver §6.3).

### 6.2 Reglas

Cada regla tiene un ID estable que se usa en el código, en `audit_events` y en la UI de `/audit`. La lista sale del diagnóstico (`services/curator/app/diagnosis.py`). La columna **Crudo** cuenta los documentos afectados en el dataset de la cátedra (19.842 películas y 61.488 reseñas), y `test_diagnosis_of_the_course_dataset` fija esos números. M08, M09, R07 y R08 no estaban en el enunciado.

| ID | Entidad | Anomalía | Crudo | Tratamiento | Ejemplo |
|---|---|---|---|---|---|
| M01 | película | Espacios espurios en el título | 417 | `strip`, colapsar espacios internos, Unicode NFC | `"  Heat "` → `"Heat"` |
| M02 | película | Año inválido (string con basura, `circa`, entero negativo), `null`, o posterior al estreno | 527 | Extraer 4 dígitos (valor absoluto si es negativo) y validar 1880–2026. Si hay `released` y no coincide, vale el año más antiguo de los dos; con año `null`, el de `released` (110 de 113). Sin ninguno válido, `null` + evento `flagged` | `"2015è"`, `"circa 2013"`, `-2004`, `null` |
| M03 | película | Duración corrupta | 333 | Parsear `"95"`, `"120 min"`, `"1h 30m"`; negativos a valor absoluto si quedan en rango plausible, si no `null`. Más de 600 min no es anomalía (miniseries como *Band of Brothers*) | `"-95"` → `95` |
| M04 | película | Géneros como string, o con espacios alrededor dentro de la lista | 619 | Separar por coma, barra o `\|` y hacer `strip` de cada género. El vocabulario ya es canónico, no hace falta mapa de sinónimos | `"Comedy\|Drama"`, `[" Drama "]` |
| M05 | película | Rating de IMDb mal formado | 403 | String a float, `""` → `null`; escala 0–100 a 0–10 solo si el valor es entero (IMDb usa un decimal); `-1` y fuera de rango → `null`. Los 61 `14.5` no son escala (sus copias duplicadas tienen 5.2, 6.1 o 6.4) y quedan `null` | `"7,8"` → `7.8`, `62.0` → `6.2` |
| M06 | película | `released` que no es fecha | 0 | `released` ya es `Date` en todo el crudo: el tratamiento no se implementa | — |
| M07 | película | Duplicados (copias de más) | 701 | Mismo grupo si coincide `imdb.id` **o** título normalizado + año + directores: ninguna clave alcanza sola (hay copias con año `null` y copias con otro `imdb.id`). Canónica: la más completa, en empate el ObjectId menor; merge de campos faltantes; `merged_from` | — |
| M08 | película | `imdb.votes` como string | 424 | Quitar separadores de miles; `""` → `null` | `"2,819"` → `2819` |
| M09 | película | `rated` con mayúsculas inconsistentes | 3 | Pasar a mayúsculas | `"Not Rated"` → `"NOT RATED"` |
| R01 | reseña | Fecha que no es `Date` | 910 | ISO, `dd/mm/aaaa` (formato dominante: 105 casos solo encajan como día/mes y ninguno como mes/día; 70 ambiguos, leídos como día/mes y marcados `ambiguous`; los 4 con día igual al mes no lo son) y epoch en milisegundos. `yesterday` (197): el timestamp del `_id` de la reseña (cuándo la cátedra generó el documento, 2026-11-10) menos un día. `circa 2023` (184): ver D12 | `"06/04/2024"`, `1707057516000` |
| R02 | reseña | `movie_id` con tipo inconsistente o apuntando a un duplicado | 2.330 | Normalizar a ObjectId y remapear al id canónico. En el crudo todos son ObjectId: los 2.330 apuntan a copias | — |
| R03 | reseña | Huérfana | 350 | Eliminar | — |
| R04 | reseña | Comentario basura | 1.310 | Lista (`"..."`, `"none"`, `"no comment"`, `"asdf"`, `"n/a"`, `"test"`, …) + heurísticas (sin caracteres alfanuméricos, un solo carácter repetido). `"ok"`, `"good"` y `"nice"` no entran: son opiniones (L02). Con rating válido: se conserva el voto sin texto. Sin rating: se elimina (D4) | `"..."`, `"   "` |
| R05 | reseña | Voto duplicado usuario+película | 473 | Contado después del remapeo de R02 y sin las reseñas que elimina R08 (458 en el crudo tal cual). Conservar uno: con texto válido > más reciente > texto más largo | — |
| R06 | reseña | Rating con tipo o rango inválido | 2.084 | `"4"` → `4`; fuera de 1–5 (`0`, `6`, `10`, `100`, `999`, `-1`) → `null` (y pasa a L01 si tiene texto) | — |
| R07 | reseña | Fecha futura | 25 | Se conserva y se audita como `flagged`. El conteo depende del momento de la corrida | `2027-01-08` |
| R08 | reseña | `user_id` fuera del universo del enunciado (`usr_0001`–`usr_2000`) | 459 | Eliminar: son todas `"Anonymous"` sin email (228 con `user_id` vacío y 231 con `usr_0000`), no hay a quién atribuir el voto ni se pueden elegir en el selector de usuario | `""`, `"usr_0000"` |
| L01 | reseña | `rating: null` con comentario en inglés | 928 | LLM infiere entero 1–5 con confianza y justificación | — |

Cada regla es una función pura con tests unitarios (fixture sucio → resultado esperado). Lo que la validación final detecta y ninguna regla explica se audita como `UNCLASSIFIED` en lugar de ignorarse.

### 6.3 Integración con el LLM

**L01 — Imputación de ratings (obligatoria).**

- Prompt de sistema con rúbrica explícita de 1 a 5 estrellas y *few-shot* con reseñas reales del dataset (una por estrella, elegidas automáticamente entre las que tienen rating).
- Salida estructurada `{"rating": 1-5, "confidence": 0-1, "rationale": "≤ 25 palabras"}` usando el soporte de JSON schema de Ollama; validación Pydantic; hasta 2 reintentos; si sigue fallando, la reseña queda `unresolved` (auditada, excluida del entrenamiento).
- Temperatura 0, concurrencia configurable (2–4), caché en `llm_cache`: si el curator se reinicia, no repite inferencias.
- Progreso publicado en `system_state` y `curation.progress` (“312/480”), visible en el banner y en `/audit`.

**Calibración (lo que convierte “usamos un LLM” en “medimos al LLM”).** Tomamos una muestra estratificada de reseñas *con* rating conocido (N configurable, por defecto 100), ocultamos el rating y le pedimos al LLM que lo infiera. Reportamos exactitud exacta, exactitud ±1, MAE y matriz de confusión. Lo usamos en la semana 2 para elegir modelo y versión de prompt, y lo mostramos en `/audit`.

**Tareas LLM opcionales (si sobra tiempo):** L02, juez de textos cortos ambiguos para spam (`"ok"` o `"meh"` son opiniones, `"asdf"` no); L03, juez de casi-duplicados que la clave exacta no resuelve.

**Elección de modelo (D3).** Candidatos a medir en semana 0 sobre CPU: `qwen2.5:3b`, `qwen2.5:1.5b`, `llama3.2:3b` (o el modelo chico vigente que mejor rinda). Medimos segundos por reseña y exactitud sobre 50 reseñas etiquetadas.

> **Resultado ([ADR 0001](docs/adr/0001-modelo-llm.md)):** `llama3.2:3b`, una reseña por pedido. Las reseñas nulas son como máximo 928 y L01 tarda hasta ~28 min en CPU con 4 pedidos en paralelo, no los ~10 min que se habían supuesto. Ese objetivo era propio (el enunciado no fija tiempo de cold start), y bajarlo con lotes o imputando después de publicar cuesta calidad o contradice el enunciado. L01 queda dentro de la curación.

### 6.4 Auditoría y ruta `/audit`

```json
// dcicflix.audit_events
{
  "run_id": "cur-20261120-1800",
  "rule": "L01",
  "entity": "review",
  "entity_id": "5a9427648b0beebeb69579e7",
  "action": "imputed",                       // updated | deleted | merged | imputed | remapped
  "before": { "rating": null, "text": "An absolute masterpiece of tension..." },
  "after":  { "rating": 5, "rating_source": "llm" },
  "evidence": {
    "model": "qwen2.5:3b",
    "prompt_version": 2,
    "confidence": 0.86,
    "rationale": "Strongly positive language praising acting and direction."
  },
  "ts": "2026-11-20T18:07:31Z"
}
```

La página `/audit` (accesible solo por URL, sin enlace en la navegación, con `noindex`) muestra:

- **Encabezado de corrida:** `run_id`, duración, modelo LLM, versión de reglas.
- **Tablero macro:** una tarjeta por regla con “detectadas / saneadas” y un gráfico antes vs. después por categoría.
- **Panel LLM:** cantidad imputada, distribución de estrellas inferidas, métricas de calibración y matriz de confusión.
- **Explorador:** tabla paginada filtrable por regla, entidad o id; cada fila se despliega con el diff antes/después resaltado y la justificación del LLM.
- **Durante `CURATING`:** progreso en vivo paso a paso.

### 6.5 Idempotencia y reanudación

Si el curator muere, `restart: on-failure` lo relanza: descarta las colecciones `*_staging` y reprocesa. Es barato porque las reglas deterministas tardan segundos sobre ~80.000 documentos y las inferencias LLM ya están en caché.

---

## 7. Motor de recomendaciones

### 7.1 Qué nos dicen los datos

2.000 usuarios y ~61.000 reseñas dan ~30 reseñas por usuario, pero sobre ~20.000 películas quedan ~3 reseñas por película y una densidad de la matriz usuario-ítem de ≈ 61.000 / (2.000 × 20.000) ≈ **0,15 %**. Muchas películas tendrán cero o pocas reseñas: el filtrado colaborativo puro no puede recomendarlas ni calcularles similares, y el filtrado por contenido puro ignora el gusto real de la comunidad. Esa es la justificación del **híbrido** (a confirmar con la distribución real en el diagnóstico).

### 7.2 Componentes

1. **Prior de popularidad bayesiano** (fórmula ponderada estilo IMDb): `WR = v/(v+m)·R + m/(v+m)·C`, combinando votos de IMDb y ratings de la comunidad. Sirve de fallback y de término de re-ranking.
2. **Contenido.** *Metadata soup* (géneros y directores con más peso, top-5 del reparto, palabras de `plot`) → TF-IDF con bigramas. Vecinos top-50 por película calculados con producto disperso **por bloques**: nunca una matriz densa 20.000 × 20.000 (400 M celdas ≈ 1,6 GB en float32). Opcional: embeddings de `fullplot` con `fastembed` mezclados con TF-IDF.
3. **Colaborativo.** SVD (`scikit-surprise`) sobre ratings 1–5 (incluidos los imputados por el LLM, con menor peso), hiperparámetros por grid search chico con validación cruzada.
4. **Co-visualización.** Similitud ítem-ítem entre películas valoradas alto por los mismos usuarios, solo para pares con soporte mínimo.
5. **Fusión en dos etapas.**
   - *Retrieval:* ~300 candidatos desde vecinos de contenido de lo que el usuario valoró ≥ 4, top de SVD y populares de sus géneros preferidos.
   - *Re-ranking:* `score = α(n)·SVD + β(n)·afinidad_contenido + γ·prior`, donde α crece con la cantidad *n* de reseñas del usuario (con pocas reseñas pesa más el contenido y la popularidad). MMR para diversidad, se excluyen películas ya vistas y cada ítem lleva una explicación (“Porque valoraste alto *Heat*”).
   - *Similares:* mezcla contenido + co-visualización, ponderando la co-visualización solo cuando hay soporte.

### 7.3 Serving y latencia

Todo se precomputa al entrenar: top-50 por usuario (2.000 × 50) y top-20 similares por película (20.000 × 20), junto con los metadatos mínimos para pintar tarjetas (título, año, póster). Un endpoint es un lookup en diccionario más serialización. El gateway usa un cliente HTTP persistente (keep-alive) para no pagar conexión por request. El entrenamiento corre en un **proceso separado** (no en un hilo, por el GIL) y al terminar se reemplaza atómicamente la referencia al modelo. Los artefactos se versionan con `catalog_version` en `/models`.

### 7.4 Cold start en sus tres sentidos

- **Del sistema:** el recomendador espera `catalog.cleaned` (§4); mientras tanto la UI muestra el estado.
- **De usuario:** con pocas reseñas pesa más el prior y sus géneros; con cero, populares del catálogo.
- **De ítem:** películas sin reseñas entran por contenido.

### 7.5 Actualización online

Al consumir `interaction.persisted`, el recomendador actualiza el perfil del usuario y recalcula *solo* sus top-50 en background (fold-in de cientos de milisegundos, nunca dentro de un request). Un reentrenamiento completo corre periódicamente (cada N interacciones nuevas o T minutos) en el proceso separado.

### 7.6 Evaluación offline

Split temporal por usuario (último 20 % de sus reseñas como test). Métricas: RMSE/MAE para SVD; Precision@10, Recall@10 y NDCG@10 para ranking; cobertura de catálogo y diversidad intra-lista. Comparamos popularidad vs. contenido vs. SVD vs. híbrido y la tabla va al README. Reproducible con `docker compose run --rm recommender python -m app.eval`.

---

## 8. Asistente LLM: traducción y chat

**Traducción multilingüe** (módulo `translate` del assistant):

- Traduce `plot`, `fullplot` y reseñas al idioma elegido (español por defecto; suite propuesta: es, pt, fr, it, de, D7). Los títulos y nombres propios se preservan por instrucción explícita en el prompt.
- Se pide bajo demanda (toggle “Ver en español” o selector global de idioma) y se cachea en `llm_cache`: la segunda vez es instantánea.
- Concurrencia limitada para no saturar Ollama; la UI muestra cada texto traducido a medida que llega.

**Chat cinéfilo** (módulo `chat`, RAG sobre nuestro catálogo):

1. **Intención estructurada:** el LLM convierte el mensaje en JSON (`genres`, rango de años, palabras clave, títulos mencionados, idioma).
2. **Retrieval:** filtros en Mongo + `recommender /search` (índice TF-IDF en memoria) + similares de los títulos mencionados + recomendaciones del usuario activo.
3. **Generación:** contexto con ~8 candidatos; instrucción de recomendar *solo* del contexto y devolver los IDs citados, que el frontend renderiza como tarjetas clickeables. Si nada encaja, lo dice.
4. **Streaming SSE** hacia el widget. El historial vive en el cliente (últimos 6 turnos).

Ejemplos de aceptación: “Recomendame una película de ciencia ficción de los 90 con un giro inesperado” y “¿Qué tienen en común Inception e Interstellar?”.

---

## 9. Frontend

**Rutas:** `/` (inicio: banner de estado, “Recomendadas para vos”, catálogo con filtros y búsqueda), `/movies/:id` (ficha completa, reseñas paginadas, “Películas similares”, formulario voto+reseña, traducción), `/audit` (oculta). nginx usa `try_files $uri /index.html` para que `/audit` funcione por URL directa.

**Layout global:** header con búsqueda, selector de usuario (combobox con búsqueda sobre `usr_0001`–`usr_2000`, muestra cantidad de reseñas, se recuerda entre visitas), selector de idioma, banner de estado y botón flotante del chat.

**Estado del sistema:** un hook `useSystemStatus` abre el SSE de `/api/status/stream` (con polling cada 5 s como fallback) y expone fase y flags por contexto. Cada componente consulta su flag; nadie reimplementa la lógica de fases.

**Comportamiento por fase:** en `CURATING` el catálogo, las carátulas, las sinopsis y las reseñas previas son navegables; las secciones de recomendación muestran un estado “en preparación” con el progreso, y el formulario de voto aparece deshabilitado con el motivo. Al pasar a `READY`, todo se habilita solo, sin recargar.

**Voto + reseña:** estrellas 1–5 y texto en una sola acción (D10). Tras el `202` se muestra la reseña como “pendiente” y pasa a “publicada” cuando `GET /api/interactions/{id}` (o el SSE) confirma. Si el usuario ya había votado esa película, se precarga para editar (upsert, D9).

**Detalles que se notan:** muchos pósters de `sample_mflix` están rotos, así que `MovieCard` tiene fallback con un placeholder generado (título + año). Skeletons de carga, estados vacíos y de error, diseño responsivo, contraste y foco de teclado razonables.

**Kit de componentes compartido** (lo arma C para que las partes de A y B se vean iguales): `MovieCard`, `MovieCarousel`, `StatusBanner`, `FeatureGate`, `Stars`, `Badge`, `Skeleton`, `Pagination`, `DiffView`.

---

## 10. Estructura del repositorio

```
dcic-flix26/
├── README.md                    # entregable técnico (se completa al final)
├── PLAN.md                      # este documento (luego pasa a docs/)
├── AGENTS.md                    # convenciones para humanos y asistentes de IA
├── docker-compose.yml
├── docker-compose.dev.yml       # solo desarrollo: puertos de debug, UI de RabbitMQ (no existe aún; se crea cuando haga falta)
├── .env.example                 # opcional: el sistema funciona sin .env
├── .editorconfig  .gitignore  .dockerignore  .pre-commit-config.yaml
├── pyproject.toml               # config común de ruff y pytest
├── dataset/                     # provisto por la cátedra (no se modifica)
├── infra/
│   ├── mongo/initdb/            # usuarios por servicio (según D5)
│   └── ollama/pull-model.sh
├── shared/                      # paquete Python dcicflix_shared
│   └── dcicflix_shared/
│       ├── config.py            # base de pydantic-settings
│       ├── logging.py           # logs JSON homogéneos (ts, level, service, msg, correlation_id)
│       ├── mongo.py             # cliente con reintentos
│       ├── retry.py             # retry_with_backoff, usado por mongo.py y messaging.py
│       ├── messaging.py         # conexión, declare_topology(), publish con confirms
│       ├── state.py             # lectura/escritura tipada de system_state
│       ├── llm.py               # cliente LLM, salida JSON validada, reintentos, caché
│       └── contracts/           # modelos Pydantic de mensajes y documentos (ids como strings hex, también en Mongo)
├── services/
│   ├── gateway/
│   │   ├── Dockerfile  pyproject.toml  uv.lock
│   │   ├── app/
│   │   │   ├── main.py  config.py
│   │   │   ├── routers/         # catalog, status, interactions, recommendations, audit, assistant
│   │   │   └── adapters/        # raw_catalog.py: lectura tolerante del crudo
│   │   └── tests/
│   ├── ingest-worker/           # misma plantilla
│   ├── curator/
│   │   └── app/
│   │       ├── pipeline.py  diagnosis.py  audit.py  calibration.py
│   │       ├── rules/movies/    # m01_title.py … m09_rated.py: detector + tratamiento
│   │       ├── rules/reviews/   # r01_date.py … r08_user.py
│   │       └── llm/imputation.py
│   ├── recommender/
│   │   └── app/                 # training/, serving/, eval/
│   └── assistant/
│       └── app/                 # translate/, chat/
├── frontend/
│   ├── Dockerfile               # build Vite + nginx
│   ├── nginx.conf
│   └── src/                     # pages/, components/, api/, hooks/, i18n/
├── docs/
│   ├── adr/                     # decisiones de arquitectura, una página cada una
│   └── diagrams/
└── scripts/
    ├── smoke_test.sh            # verificación de punta a punta tras el up
    ├── check_network_isolation.sh
    ├── resilience_test.py       # votos con el worker caído y rabbitmq reiniciado
    └── bench_latency.py
```

El paquete `shared/` entra a cada imagen con `build.additional_contexts` de Compose (`COPY --from=shared . /opt/shared`), sin duplicar código entre servicios.

---

## 11. Convenciones y flujo de trabajo

**Git.** `main` protegida; ramas cortas `feat/<área>-<descripción>` o `fix/…`; Conventional Commits; squash merge. Issues en GitHub Projects con etiquetas por área (`area:curator`, `area:recommender`, `area:frontend`, …) y milestones M0–M3.

**Pull Requests.** Un review obligatorio de **otro** integrante, en rotación: A revisa a C, B revisa a A, C revisa a B. Plantilla de PR con checklist: tests pasan, sin código muerto ni prints de debug, sin comentarios genéricos que repiten el código, sin dependencias nuevas sin justificar, contratos actualizados si cambiaron, README actualizado si corresponde.

**Política de IA (`AGENTS.md`).** El enunciado alienta usar agentes de IA y evalúa que se note la revisión humana. Para eso:

- `AGENTS.md` en la raíz describe la plantilla de servicio, el uso obligatorio de `shared/`, el formato de logs y errores, la nomenclatura y lo que *no* hacer. Todos configuramos nuestro asistente (Claude Code, Cursor, Copilot, etc.) para leerlo, así el código de los tres sale con el mismo estilo.
- Regla de oro: quien abre el PR tiene que poder explicar cada línea. El reviewer puede preguntar cualquier cosa y el PR no se mergea hasta que la respuesta sea convincente.
- Nada de pegar bloques generados sin adaptar: se eliminan comentarios del tipo “Here we…”, código de ejemplo y manejos de error que no aplican.

**Plantilla de servicio Python** (idéntica en los cinco): `app/main.py`, `app/config.py` (hereda de `shared`), `app/routers/` o `app/handlers/`, `tests/`; Dockerfile multi-stage con `uv`, usuario no-root, `.dockerignore`; endpoints `/health` y `/ready`. En M0 la carpeta `tests/` solo existe donde ya hay lógica (`shared` y `gateway`): cada servicio la crea con su primera prueba. El `/ready` del assistant solo chequea Mongo hasta que use el LLM.

**CI (GitHub Actions):** `ruff check`, `ruff format --check`, `pytest` por servicio, ESLint + `tsc`, `vitest`, `deptry` y `knip`, y `docker compose build`.

**Reuniones:** martes (revisión de hito, 45 min) y viernes (sincronización corta, 20 min). El resto, asincrónico por el canal del grupo.

---

## 12. División del trabajo

### 12.1 Criterio

División **vertical por dominio**: cada integrante es dueño de un criterio grande de la rúbrica, desde el backend hasta su parte de la UI y su sección del README. Así nadie queda bloqueado esperando “la capa de otro” y la responsabilidad frente a la cátedra queda clara. C además es responsable de integración (compose y gateway), y por eso tiene menos carga algorítmica.

En el gateway cada uno agrega su propio router: C arma el esqueleto, catálogo, estado e interacciones; A agrega `audit` y el proxy de traducción; B agrega recomendaciones y el proxy de chat. En el assistant, B es dueño del servicio y del módulo `chat`; A escribe el módulo `translate`.

### 12.2 Resumen

| | Integrante A — Datos y curación | Integrante B — Recomendación y chat | Integrante C — Plataforma, mensajería y frontend |
|---|---|---|---|
| Servicios | `curator`, `ollama` + `ollama-init`, init de Mongo (con C) | `recommender`, `assistant` (servicio y chat) | `docker-compose.yml`, redes, `shared/`, `gateway`, `ingest-worker`, `frontend` |
| UI | `/audit`, toggle de traducción y selector de idioma | “Recomendadas para vos”, “Similares”, widget de chat | Layout, kit de componentes, catálogo, ficha, reseñas, selector de usuario, voto+reseña, banner de estado |
| LLM | Cliente compartido, imputación, calibración, traducción | Chat con RAG | — |
| Rúbrica principal | Agente + LLM (25 %) | Recomendador (25 %) | Orquestación (20 %) + RabbitMQ (5 %) |
| Rúbrica compartida | Frontend/LLM (traducción) | Frontend/LLM (chat) | Frontend/UX (20 %) |
| README | Limpieza y LLM, `/audit`, traducción | Recomendador y evaluación, chat | Ejecución, arquitectura y redes, mensajería |

### 12.3 Tareas por integrante

#### Integrante A — Datos y curación (`Alejo`)

- [x] **M0** Inspeccionar `dataset/` y definir con C la estrategia de init de Mongo (D5). *(hecho por C: `dataset/` se monta de solo lectura y el script de la cátedra corre sobre una copia temporal)*
- [x] **M0** Benchmark de modelos en Ollama sobre CPU: segundos por reseña y exactitud sobre 50 reseñas etiquetadas → elegir modelo (D3). *(`llama3.2:3b`, ver ADR 0001)*
- [x] **M0** Borrador de esquemas limpios (`movie`, `review`, `audit_event`) en `shared/contracts`. *(revisado contra el crudo; `audit_runs` se agrega en M1 y la evidencia del LLM se tipa en M2)*
- [x] **M1** Diagnóstico del crudo → lista definitiva de anomalías, incluidas las no enumeradas en el enunciado. *(§6.2: aparecieron M08, M09, R07 y R08 (usuarios fuera de `usr_0001`–`usr_2000`); el conteo por regla queda en `audit_runs.diagnosis`, primer paso de cada corrida en `curation.py`)*
- [x] **M1** Reglas M01–M09 y R01–R08 con tests unitarios. *(cada regla en su módulo con detector y tratamiento puros; el diagnóstico usa esos detectores. M06 solo detecta)*
- [x] **M1** Escritura de `audit_runs` / `audit_events`, staging + rename, `system_state` y evento `catalog.cleaned`. *(`pipeline.py` compone las reglas en memoria y `publication.py` publica; `audit_events` también pasa por staging. Sobre el crudo quedan 19.141 películas y 60.206 reseñas, 0 `UNCLASSIFIED`. Una curación nueva conserva las reseñas `source: user` de `reviews`: se remapean por `merged_from`, reemplazan a la seed del mismo voto (D9) y, si la película ya no existe, se auditan como R03)*
- [x] **M1** `shared/llm.py`: cliente, salida JSON validada, reintentos y caché (lo reutiliza B). *(`LlmClient.complete()` valida con Pydantic, reintenta 2 veces las respuestas inválidas y 3 los errores de red/5xx; la caché va por hash de tarea, modelo, `prompt_version` y mensajes. Las variables `LLM_*` entran al compose y la concurrencia se limita en el servicio que lo use: L01 en M2, assistant de B)*
- [x] **M2** L01 con few-shot, progreso y reanudación; calibración con métricas. *(una inferencia por texto normalizado: 842 textos para 2.130 reseñas, 25 min en CPU con concurrencia 2. Calibración: 86 % exacta y 100 % con ±1; el acuerdo con la plantilla de los 838 textos repetidos da lo mismo. Ver la actualización del ADR 0001)*
- [x] **M2** Router `audit` en el gateway + página `/audit` completa. *(`/summary` devuelve el `AuditRun` del catálogo publicado y `/events` filtra por regla, entidad, acción y prefijo de id; antes de la primera publicación los dos responden 404 `AUDIT_NOT_READY`. La página muestra el progreso en vivo durante `CURATING` y, mientras tanto, la última corrida publicada)*
- [x] **M2** Módulo `translate` del assistant + toggle y selector de idioma en la UI. *(un pedido por texto con a lo sumo 3 en vuelo, así cada sinopsis o reseña aparece apenas llega; la ficha de *The Godfather* tarda ~55 s la primera vez y ~0,1 s desde `llm_cache`. El selector global se recuerda entre visitas y el toggle de la ficha alterna con el original; en `CURATING` los dos quedan deshabilitados)*
- [x] **M3** Medir tiempo de cold start, pulir casos borde, sección del README. *(cold start de 27,4 min hasta `READY` en la máquina de desarrollo, 25,5 de ellos en L01. Con Ollama apagado 107 s en medio de L01, el curator se relanzó 9 veces y retomó desde `llm_cache` (+54 s en total). Casos borde corregidos: DEGRADED de ~6 s en el warm start, banner con progreso viejo mientras la curación está caída y el log del curator sin avance de L01 y lleno de requests de httpx. README: #41)*

#### Integrante B — Recomendación y chat (`Arista`)

- [x] **M0** Esqueleto de `recommender` con endpoints stub (populares) para destrabar el frontend. *(esqueleto base creado por C; endpoints reales de recomendaciones, similares, búsqueda y health implementados en M1/M2)*
- [x] **M0** Esqueleto de `assistant` (servicio, health, uso del cliente LLM de `shared`). *(servicio base creado por C; integrado a `shared/llm.py` con `LlmClient.complete()` y `LlmClient.stream()`)*
- [x] **M1** Carga del catálogo limpio, prior bayesiano, TF-IDF y similares precomputados por bloques. *(`catalog.py`, `popularity.py`, `content.py` en bloques de 256 filas sin matriz densa `N × N`)*
- [x] **M1** Ciclo de vida: espera de `catalog.cleaned`, entrenamiento, artefactos versionados, warm start, `recommender.ready`. *(`lifecycle.py` + `model.py`: artefactos `state-v3.pkl`, `tfidf.npz` y `meta.json` en `/models`; entrenamiento completo en ~45 s)*
- [x] **M2** SVD, co-visualización, fusión híbrida, MMR y explicaciones. *(`collaborative.py` + `hybrid.py`: SVD con CV 3-fold, co-visualización con shrinkage, fusión adaptativa con α(n), MMR λ=0,75 y explicaciones por componente dominante)*
- [x] **M2** Consumo de `interaction.persisted`: fold-in del usuario y reentrenamiento periódico en proceso separado con swap atómico. *(`model.py` + `lifecycle.py`: ridge cerrado en milisegundos y reentrenamiento en `ProcessPoolExecutor` cada 100 votos o 30 min)*
- [x] **M2** Router de recomendaciones en el gateway + carruseles en la UI. *(proxy con fallback a populares de MongoDB en `DEGRADED` + carruseles "Recomendadas para vos" y "Similares" con explicaciones)*
- [x] **M2** Evaluación offline reproducible con tabla comparativa. *(`python -m app.eval`: split temporal 80/20 por usuario; SVD RMSE 0,7789 vs. 0,8895 de la media global; híbrido con 19,07 % de cobertura y 0,956 de diversidad)*
- [x] **M2→M3** Chat RAG (intención → retrieval → generación en streaming) + widget. *(PRs #38, #39, #40 y fix de grounding: SSE con etapas y heartbeats cada 15 s, retrieval combinado MongoDB + recommender con degradación, citas validadas y tarjetas clicables)*
- [x] **M3** `bench_latency.py` (p95 por endpoint vía nginx) y sección del README. *(p95 5,2 y 6,5 ms en máquina de desarrollo; 23,9 y 11,6 ms en notebook WSL2; secciones de recomendador y chat agregadas al README)*

#### Integrante C — Plataforma, mensajería y frontend (`Fede`)

- [ ] **M0** Repo: estructura, `AGENTS.md`, pre-commit, CI, plantilla de PR, tablero y milestones. *(hecho salvo el tablero y los milestones de GitHub; el CI se confirma al abrir el PR de M0)*
- [x] **M0** *Walking skeleton*: los diez servicios en versión mínima con redes y healthchecks; `docker compose up --build` levanta todo.
- [x] **M0** `shared/`: config, logging, mongo, messaging (`declare_topology`), state.
- [x] **M0** OpenAPI inicial del gateway con respuestas stub.
- [x] **M1** Gateway: catálogo (adaptador tolerante para el crudo y lectura del limpio), status + SSE, conmutación de catálogo, flags.
- [x] **M1** Mensajería: publish con confirms, `ingest-worker` idempotente, DLQ, `interaction_log`, `interaction.persisted`.
- [x] **M1** Frontend: layout, kit de componentes, catálogo con filtros y búsqueda, ficha, reseñas paginadas, selector de usuario, banner de estado.
- [x] **M2** Formulario voto+reseña con estados pendiente/publicada y bloqueo por fase en UI y API. *(#22)*
- [x] **M2** `check_network_isolation.sh`, `smoke_test.sh` y prueba de resiliencia de mensajes. *(`resilience_test.py`: 50 votos con el worker detenido y `rabbitmq` reiniciado con ellos en cola; los 50 quedan persistidos, sin duplicados ni DLQ, en 23 s. Los tres scripts pasan contra el stack)*
- [x] **M3** Pulido responsivo, warm start medido, prueba en clon limpio, secciones del README y diagramas. *(clon limpio del 30/11 sobre `29c8d7f`: cold start de 59 min, warm start de 8,2–9,0 s, las fases 1 a 5 de `docs/prueba-clon-limpio.md` pasan. Fix del DEGRADED de ~0,4 s en el warm start. Responsive verificado a 375 px. README con dos diagramas mermaid de arquitectura y redes)*

### 12.4 Contratos de integración entre integrantes

| Contrato | Lo entrega | Lo usa | Fecha |
|---|---|---|---|
| `system_state` + helpers en `shared/state.py` | C | A, B | M0 |
| Topología RabbitMQ + `declare_topology()` | C | A, B | M0 |
| OpenAPI del gateway (stubs) | C | A, B, C (frontend) | M0 |
| API stub del recommender | B | C | M0 |
| Esquemas limpios en `shared/contracts` | A | B, C | M0 borrador, M1 final |
| Evento `catalog.cleaned` real | A | B, C | M1 |
| `shared/llm.py` | A | B | M1 |
| Evento `interaction.persisted` | C | B | M1 |
| Kit de componentes del frontend | C | A, B | M1 |
| API de traducción y chat (stubs) | A, B | C | M1 |

### 12.5 Balance de carga

Puntos relativos (1 punto ≈ 2 horas de trabajo enfocado; estimación gruesa para detectar desbalances, no para controlar a nadie).

| Integrante A | pts | Integrante B | pts | Integrante C | pts |
|---|---|---|---|---|---|
| Diagnóstico | 3 | Stubs y esqueletos | 2 | Repo, CI, AGENTS.md | 2 |
| Reglas M/R + tests | 8 | Datos, prior, contenido | 5 | Walking skeleton compose | 4 |
| Auditoría, staging, estado, evento | 3 | Ciclo de vida y artefactos | 3 | `shared/` | 3 |
| Cliente LLM | 2 | SVD, híbrido, MMR | 6 | Gateway: catálogo, status, SSE | 4 |
| L01 + calibración | 5 | Online y reentrenamiento | 3 | Mensajería + worker | 4 |
| `/audit` (API + UI) | 4 | Recs (API + UI) | 2 | Frontend núcleo + kit | 8 |
| Traducción (backend + UI) | 3 | Evaluación offline | 3 | Voto+reseña | 2 |
| Reanudación, README | 2 | Chat (backend + widget) | 6 | Scripts de verificación | 2 |
| | | Latencia, README | 1 | Pulido, README | 2 |
| **Total** | **30** | **Total** | **31** | **Total** | **31** |

Si en la revisión de un hito alguien viene muy atrasado, se reasignan tareas de borde (README, scripts, pulido de UI) antes que tareas centrales.

---

## 13. Cronograma e hitos

| Hito | Fecha | Entregable verificable |
|---|---|---|
| **M0 — Esqueleto** | mar 17/11 | `docker compose up --build` levanta los diez servicios mínimos; redes aisladas verificadas; contratos v0 mergeados; modelo LLM elegido; estrategia de init de Mongo definida |
| **M1 — Punta a punta** | mar 24/11 | Cold start real con reglas deterministas → `catalog.cleaned` → recomendador con contenido → el frontend se desbloquea solo; un voto viaja por RabbitMQ y se persiste |
| **M2 — Funcionalidad completa** | mar 01/12 | LLM imputando con calibración, `/audit` completo, híbrido con evaluación, traducción, voto con confirmación, warm start funcionando |
| **M3 — Congelamiento** | sáb 05/12 | Chat, pulido, README completo; checklist §14 pasando en un clon limpio en una máquina que no sea de desarrollo |
| **Entrega** | mar 08/12, 23:59 | Tag `v1.0`. Del 06 al 08/12 solo se corrigen bugs |

---

## 14. Checklist de aceptación pre-entrega

Se ejecuta completo en M3 y de nuevo el 07/12, siempre sobre un `git clone` limpio, sin `.env` y sin imágenes en caché. Protocolo paso a paso: [`docs/prueba-clon-limpio.md`](docs/prueba-clon-limpio.md).

- [x] `docker compose up --build` levanta todo sin ningún paso manual. Tiempo de cold start medido: **59 min** en el clon limpio (4,7 de build y modelo, 52,7 de L01, 1,3 de entrenamiento). *(27,4 min en una corrida anterior en la máquina de desarrollo con caché)*
- [x] Durante `CURATING`: catálogo, carátulas, sinopsis y reseñas previas navegables; banner visible; recomendaciones y votos bloqueados en la UI **y** en la API (`503 CATALOG_NOT_READY`).
- [x] Al terminar la curación, la UI se desbloquea sola, sin recargar.
- [x] Warm start (`docker compose down` + `up`): `READY` en menos de 10 s; el log del curator dice que no reprocesa. *(8,2–9,0 s en cinco corridas del clon limpio, sin DEGRADED tras el fix del gateway. Ver `LIMITACIONES.md`)*
- [x] `docker compose down -v` + `up` vuelve a un cold start completo.
- [x] `check_network_isolation.sh` pasa: el frontend no resuelve ni alcanza `mongo`.
- [x] `bench_latency.py`: p95 < 100 ms en recomendaciones y similares, medido a través de nginx. *(6,2 y 6,5 ms en el clon limpio, 0 errores)*
- [x] Resiliencia: con `ingest-worker` detenido se envían 50 votos; al relanzarlo hay 50 persistidos. Reiniciar `rabbitmq` con mensajes en cola no pierde ninguno. *(`scripts/resilience_test.py`)*
- [x] Integridad: 0 reseñas huérfanas, 0 duplicados `(user_id, movie_id)`, todos los tipos y rangos válidos (postcondiciones en `/audit`). *(0, 0 y 0 sin clasificar en el clon limpio: 19.141 películas y 60.206 reseñas)*
- [x] `/audit` accesible por URL directa, sin enlace en la navegación, con métricas macro y detalle.
- [x] README con todas las secciones que pide el enunciado (§9 del enunciado). *(tabla de evaluación y tiempos actualizados con la corrida del clon limpio)*
- [x] Limpieza de código: sin `TODO`, prints ni `console.log` olvidados; `deptry` y `knip` sin hallazgos; todas las imágenes con versión fijada. *(CI verde en `29c8d7f`)*

---

## 15. Riesgos y mitigaciones

| Riesgo | Prob. | Impacto | Mitigación | Dueño |
|---|---|---|---|---|
| LLM en CPU demasiado lento para el cold start | Alta | Alto | Benchmark en M0, modelo chico, concurrencia, caché, calibración después de la señal, proveedor externo opcional por `.env` | A |
| Máquina de los docentes con poca RAM | Media | Alto | Presupuesto total < 6 GB, documentar requisitos mínimos en el README, sin matrices densas | C, B |
| Anomalías no enumeradas en el enunciado | Alta | Medio | Diagnóstico en M1, categoría `UNCLASSIFIED` auditada, validación final por esquema | A |
| Timing del initdb de Mongo | Media | Alto | Healthcheck por hostname, reintentos en `shared/mongo.py`, probar `down -v` + `up` en cada hito | C |
| `scikit-surprise` no instala en la imagen | Media | Medio | Verificar en M0; fijar versiones de Python/numpy o reemplazar por SVD/ALS propio con scipy | B |
| Infierno de integración al final | Media | Alto | Walking skeleton en M0, contratos primero, hitos semanales de punta a punta | C |
| Estilos dispares por código generado con IA | Alta | Medio | `AGENTS.md`, plantilla común, `shared/`, review cruzado obligatorio | Todos |
| Pósters rotos del dataset | Alta | Bajo | Fallback con placeholder generado | C |
| Contención de Ollama entre curación, traducción y chat | Media | Medio | Traducción y chat bloqueados durante `CURATING`, concurrencia limitada en assistant | A, B |

---

## 16. Decisiones abiertas

Cada una tiene una propuesta por defecto: si nadie objeta antes de M0, queda adoptada y se registra como ADR en `docs/adr/`.

| # | Decisión | Propuesta por defecto | Decide |
|---|---|---|---|
| D1 | Lenguaje del backend | Python 3.12 + FastAPI en los cinco servicios | Equipo |
| D2 | Proveedor LLM | Ollama local por defecto; API externa compatible con OpenAI solo como opción por `.env` | Equipo |
| D3 | Modelo LLM | **Decidida:** `llama3.2:3b` ([ADR 0001](docs/adr/0001-modelo-llm.md)) | A |
| D4 | Comentario basura con rating válido | Se conserva el voto sin texto; sin rating se elimina | A (con el equipo) |
| D5 | Montaje del dataset e init de Mongo | Según el contenido de `dataset/`: preferimos montarlo en `/dataset` y orquestarlo desde nuestro initdb | C + A |
| D6 | Puerto publicado | `8080` | C |
| D7 | Idiomas de traducción | Original + es, pt, fr, it, de | A |
| D8 | Framework frontend | React + Vite + TypeScript + Tailwind | C |
| D9 | Re-voto del mismo usuario a la misma película | Upsert: reemplaza el voto anterior | Equipo |
| D10 | Texto de reseña obligatorio | Sí, 10 a 2.000 caracteres | Equipo |
| D11 | Hardware disponible en el equipo (RAM, GPU) | Diseñar para CPU y 8 GB; GPU solo como perfil opcional | Equipo |
| D12 | Reseñas con fecha `circa 2023` (184) | El 1 de julio de 2023 (la mitad del año, el error máximo más chico), auditada como aproximada (precisión: año), sin cambiar el contrato `Review`. `yesterday` ya está decidido (§6.2, R01) | A (con el equipo) |
