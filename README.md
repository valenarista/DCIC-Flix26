# DCIC-Flix26

Plataforma de streaming con curación de datos asistida por LLM, recomendaciones y mensajería asincrónica (Tópicos Avanzados de Desarrollo Web, DCIC-UNS).

## Ejecución

Requisitos: Docker Engine 25 o superior con Compose v2. No hace falta nada más: sin `.env`, el sistema arranca con los valores por defecto de `.env.example`.

```bash
docker compose up --build
```

La interfaz queda en <http://localhost:8080>.

- **Primer arranque (cold start):** carga el dataset en Mongo, descarga el modelo del LLM (`llama3.2:3b`, ~2 GB) y corre la curación completa. Mientras tanto el catálogo se puede navegar y un banner muestra el progreso. Las recomendaciones y los votos se habilitan solos al terminar, sin recargar la página. En la máquina de desarrollo (Ryzen 7 5700 de 8 núcleos, sin GPU) llegó a `READY` en **27,4 min**: ~1 min para cargar el dataset y descargar el modelo, 25,5 min de imputación con el LLM y 45 s de entrenamiento del recomendador. En la prueba en clon limpio del 30/11 (misma máquina, sin caché de build, sin `.env` y sin el modelo descargado) tardó **59 min**: 4,7 min de build y descarga del modelo, 52,7 min de imputación y 1,3 min de entrenamiento. Con menos núcleos tarda más, porque la imputación corre en CPU.
- **Arranques siguientes (warm start):** con los volúmenes ya creados no se repite nada. El sistema llega a `READY` en 8 a 9 s (8,2–9,0 s en cinco corridas seguidas del clon limpio).
- **Volver al estado inicial:** `docker compose down -v` borra los volúmenes; el próximo `up` es un cold start completo.

Memoria: con todo levantado y el modelo cargado, el sistema ocupa ~5,9 GiB (4,7 GiB son de Ollama). Conviene darle a Docker al menos 8 GB.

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
| `assistant` | Traducción y chat cinéfilo con RAG sobre el LLM |
| `gateway` | Única puerta de la interfaz: lee catálogo, estado y auditoría; publica votos; hace de proxy hacia `recommender` y `assistant` |
| `frontend` | SPA en React servida por nginx, que reenvía `/api/*` al gateway |

```mermaid
flowchart LR
    U([Navegador]) -->|HTTP :8080| FE[frontend<br/>nginx + SPA]
    FE -->|/api/*| GW[gateway]
    GW -->|catálogo, estado, auditoría| DB[(MongoDB)]
    GW -->|interaction.submit| MQ{{RabbitMQ}}
    GW -->|recomendaciones| RE[recommender]
    GW -->|traducción y chat| AS[assistant]
    MQ --> IW[ingest-worker]
    IW -->|upsert de la reseña| DB
    IW -->|interaction.persisted| MQ
    CU[curator] -->|lee el crudo, escribe limpio y auditoría| DB
    CU -->|catalog.cleaned, curation.progress| MQ
    CU -->|imputación de ratings| OL[ollama]
    MQ -->|catalog.cleaned, interaction.persisted| RE
    RE -->|recommender.ready| MQ
    RE -->|lee el catálogo, escribe su estado| DB
    AS --> OL
    AS -->|búsqueda y recomendaciones| RE
    AS -->|catálogo y caché LLM| DB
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

**Segunda capa, en Mongo.** Cada servicio se conecta con su propio usuario (`infra/mongo/initdb/02-create-users.sh`). El gateway solo tiene lectura, el dataset crudo lo leen únicamente el gateway y el curator, y el resto recibe roles propios acotados por colección: `ingest` escribe `reviews` e `interaction_log` y lee `movies` y `system_state`; `recommender` lee `movies` y `reviews` y escribe `system_state`; `assistant` lee `movies` (para el RAG del chat) y escribe `llm_cache`. Solo el curator conserva `readWrite` sobre la base limpia porque `renameCollectionSameDB` se otorga a nivel de base (ver `LIMITACIONES.md`).

**Verificación.** `scripts/check_network_isolation.sh` prueba desde el contenedor del frontend que `mongo` no resuelve, que `mongo:27017` no es alcanzable ni por nombre ni por IP, y que el gateway sí responde.

## Ciclo de vida: cold start y warm start

El estado vive en un documento `system_state` de Mongo, que es la fuente de verdad. Cada servicio escribe solo su sección y, al arrancar, lo lee en lugar de confiar en eventos que pudo haberse perdido. El gateway traduce ese estado a una fase visible y a feature flags, que la interfaz recibe por SSE (`/api/status/stream`):

| Fase | Cuándo | Qué se habilita |
|---|---|---|
| `CURATING` | La curación no terminó | Solo navegar: catálogo, carátulas, sinopsis y reseñas previas |
| `INDEXING` | Catálogo limpio, recomendador entrenando (o cargando el modelo en un warm start) | Navegar y traducir |
| `READY` | Recomendador listo para el catálogo publicado | Todo |
| `DEGRADED` | El recomendador no responde | Todo; las recomendaciones caen a las más populares |

Las restricciones valen en la interfaz y en la API: un voto o una recomendación pedidos antes de tiempo responden `503 CATALOG_NOT_READY`.

**Cold start.** El initdb de Mongo carga el dataset y crea los usuarios. El curator detecta que no hay catálogo limpio y corre la curación; mientras tanto el gateway sirve el catálogo crudo con un adaptador tolerante. Al publicar, el curator emite `catalog.cleaned`, el recommender entrena y marca `ready`, y la interfaz se desbloquea sola.

**Warm start.** El curator ve la curación hecha con la misma versión de reglas y termina sin reprocesar. El recommender carga el modelo del volumen en lugar de reentrenar. Para que el arranque sea rápido, los healthchecks se repiten cada 1 s mientras el servicio arranca, y los servicios Python no esperan a que RabbitMQ esté sano: arrancan en paralelo y reintentan la conexión hasta que el broker abre. Si el gateway arranca antes de que el recomendador abra el puerto, durante los primeros 15 s muestra `INDEXING` ("Cargando el motor de recomendaciones") en lugar de `DEGRADED`: un recomendador que todavía no respondió nunca se está cargando, no está caído.

## Mensajería

Los votos nunca van de la interfaz a la base. El gateway publica `interaction.submit` en RabbitMQ y responde `202`; el `ingest-worker` lo persiste, y la interfaz consulta `GET /api/interactions/{id}` hasta ver `persisted`.

| Exchange | Tipo | Uso |
|---|---|---|
| `dcicflix.commands` | direct | `interaction.submit` → cola `ingest.interactions` |
| `dcicflix.events` | topic | `catalog.cleaned`, `curation.progress`, `interaction.persisted`, `recommender.ready` |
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

## Agente de curación

El `curator` lee el dataset crudo (19.842 películas y 61.488 reseñas), lo sanea en memoria y publica el catálogo limpio: **19.141 películas y 60.206 reseñas**, sin reseñas huérfanas, sin votos duplicados y sin documentos que ninguna regla explique. Nunca escribe sobre las colecciones crudas: el gateway las sigue sirviendo mientras dura la curación.

### Estrategia de limpieza

Cada anomalía es una **regla** con un ID estable (`M` para películas, `R` para reseñas, `L` para el LLM). Cada regla vive en su propio módulo (`services/curator/app/rules/`) con dos funciones puras: un detector y un tratamiento, cubiertos por tests unitarios. La lista no salió del enunciado sino de diagnosticar el crudo: M08, M09, R07 y R08 no estaban enumeradas.

| ID | Anomalía | Crudo | Tratamiento |
|---|---|---|---|
| M01 | Espacios espurios en el título | 417 | `strip`, colapsar espacios internos y Unicode NFC |
| M02 | Año inválido (`"2015è"`, `"circa 2013"`, `-2004`, `null`) | 527 | Extraer 4 dígitos y validar 1880–2026; si no coincide con `released`, el más antiguo. Sin año recuperable, `null` y marcado |
| M03 | Duración corrupta (`"120 min"`, `"1h 30m"`, negativa) | 333 | Parsear a minutos; un negativo pasa a valor absoluto si queda en rango, si no `null` |
| M04 | Géneros como string delimitado o con espacios | 619 | Separar por coma, barra o `\|` y limpiar cada género |
| M05 | Rating de IMDb mal formado (`"7,8"`, escala 0–100, `-1`) | 403 | A float en 0–10; lo irrecuperable, `null` |
| M06 | `released` que no es fecha | 0 | Solo detecta: en el crudo siempre es fecha |
| M07 | Películas duplicadas | 701 | Mismo grupo si coincide `imdb.id` o título normalizado + año + directores. Queda la copia más completa, con los campos que le faltan tomados de las otras y `merged_from` |
| M08 | `imdb.votes` como string (`"2,819"`) | 424 | Quitar separadores de miles |
| M09 | `rated` con mayúsculas inconsistentes | 3 | Pasar a mayúsculas |
| R01 | Fecha como string (ISO, `dd/mm/aaaa`, epoch, `yesterday`) | 910 | A `Date`; las ambiguas entre día y mes se leen como día/mes y se marcan |
| R02 | `movie_id` que apunta a una copia duplicada | 2.330 | Remapear a la película canónica |
| R03 | Reseña huérfana | 350 | Eliminar |
| R04 | Comentario basura (`"..."`, `"none"`, `"test"`, `"asdf"`) | 1.310 | Lista + heurísticas. Con rating válido se conserva el voto sin texto; sin rating, se elimina. `"ok"` o `"nice"` no son basura: son opiniones |
| R05 | Voto duplicado del mismo usuario a la misma película | 473 | Conservar uno: con texto válido, después el más reciente, después el texto más largo |
| R06 | Rating con tipo o rango inválido (`"4"`, `0`, `999`) | 2.084 | A entero; fuera de 1–5, `null` (y pasa a L01 si tiene texto) |
| R07 | Fecha futura | 25 | Se conserva y se marca |
| R08 | `user_id` fuera de `usr_0001`–`usr_2000` | 459 | Eliminar: son anónimas, sin nadie a quien atribuir el voto |
| L01 | `rating: null` con comentario | 928 | Imputar con el LLM (ver abajo) |

La columna **Crudo** cuenta los documentos afectados en el dataset de la cátedra, y un test la fija (`test_diagnosis_of_the_course_dataset`). El detalle de cada caso está en PLAN.md §6.2.

**El orden importa.** El pipeline (`services/curator/app/pipeline.py`) corre así:

1. **Diagnóstico:** cuenta anomalías por regla sobre el crudo. Es el "antes" de la auditoría.
2. **Películas:** normaliza (M01–M05, M08 y M09) y recién después deduplica (M07). Al revés, `" The Matrix "` y `"The Matrix"` no se reconocerían como la misma película.
3. **Reseñas:** elimina las de R08 y R03 antes de corregir nada, para no auditar correcciones de lo que igual se borra. R03 consulta el mapa de duplicados: una reseña que apunta a una copia se remapea (R02), no se borra por huérfana. Después corrige fechas, ratings y basura, y al final resuelve los votos duplicados (R05), que recién chocan una vez remapeados a la misma película.
4. **Imputación (L01):** al final, solo sobre las reseñas que sobrevivieron, para no gastar inferencia en lo que se iba a eliminar.
5. **Validación final:** cada documento se valida contra los esquemas de `dcicflix_shared.contracts`, se exigen 0 huérfanas y 0 votos duplicados (si no, la curación falla y no publica) y se vuelven a correr los detectores del diagnóstico. Es el "después". Lo que no entra en el esquema y ninguna regla explica queda fuera del catálogo como `UNCLASSIFIED`, en lugar de ignorarse: sobre el crudo son 0.
6. **Publicación:** escribe en colecciones `*_staging` y las renombra a `movies`, `reviews` y `audit_events`. Un fallo a mitad de camino nunca deja un catálogo limpio a medias.

Si el curator muere, se relanza y vuelve a empezar: las reglas tardan segundos y las inferencias ya hechas están en caché. Si la curación ya está hecha con la misma `RULES_VERSION`, termina sin reprocesar (warm start). Los votos de los usuarios (`source: user`) no están en el crudo: si una versión nueva de las reglas obliga a recurar, se conservan sobre el catálogo nuevo.

### Uso del LLM en el agente

**L01 — imputación de ratings.** El modelo es `llama3.2:3b` en Ollama, local y en CPU: no hacen falta API keys ni GPU. Se eligió midiendo tres modelos chicos en velocidad y exactitud ([ADR 0001](docs/adr/0001-modelo-llm.md)).

- **Prompt:** una rúbrica explícita de 1 a 5 estrellas y un ejemplo real por estrella, elegido automáticamente entre las reseñas con rating. Quedan fuera los textos que hay que imputar y los que declaran la nota ("4 stars"), para que el modelo interprete el tono y no lea un número.
- **Salida estructurada:** `{"rating", "confidence", "rationale"}` con JSON schema, temperatura 0 y validación con Pydantic. Una respuesta inválida se reintenta hasta 2 veces; si sigue fallando, la reseña queda sin resolver y auditada.
- **Una inferencia por texto:** llegan a L01 2.130 reseñas (las 928 nulas del crudo más las que R06 deja en `null`), pero el dataset repite textos de plantilla y son solo 842 distintos. El modelo se consulta una vez por texto y el resultado se asigna a todo el grupo, con un evento de auditoría por reseña.
- **Caché y progreso:** cada respuesta queda en `llm_cache`, así que una curación interrumpida no repite inferencias. El progreso por texto ("312/842") se ve en el banner y en `/audit`.
- **Medido en la máquina de desarrollo** (Ryzen 7 5700, sin GPU): las 2.130 reseñas imputadas en 24,9 min con 2 pedidos en paralelo, sin ninguna sin resolver. La concurrencia se ajusta con `LLM_CONCURRENCY`; en esa CPU, 4 no fue más rápido que 2 y usó más memoria.

**Calibración.** Una imputación sin medir no dice nada. Después de publicar el catálogo, para no demorar el desbloqueo, el curator toma una muestra estratificada de reseñas *con* rating conocido (20 por estrella), le oculta el rating al modelo y compara:

| Medición | Reseñas | Exacta | ±1 estrella | MAE |
|---|---|---|---|---|
| Calibración (muestra estratificada) | 97 | 86 % | 100 % | 0,14 |
| Acuerdo con la plantilla (los textos imputados que también aparecen calificados) | 838 textos | 86,5 % | 100 % | 0,13 |

Los errores son siempre de una estrella y entre notas vecinas: 2 leídas como 1 y 4 como 5, porque en esas plantillas el tono es casi el mismo. Los textos de plantilla calificados no se usan para imputar, porque el enunciado pide que lo haga el LLM: solo sirven para medirlo. Las variantes de prompt que se probaron y por qué ninguna mejoró están en el ADR.

## Auditoría: ruta `/audit`

**La ruta oculta funciona:** <http://localhost:8080/audit>. No tiene enlace en la navegación y lleva `noindex`. Antes de que termine la primera curación, muestra el progreso en vivo paso a paso; durante una curación posterior, el progreso junto a la última corrida publicada.

- **Corrida:** id, inicio, duración, versión de reglas, modelo y versión del prompt, y tiempo por paso.
- **Postcondiciones del catálogo publicado:** películas, reseñas, y 0 huérfanas, 0 votos duplicados y 0 sin clasificar, cada una con su verificación.
- **Tablero de reglas (métricas macro):** una tarjeta por regla con las anomalías detectadas en el crudo, las corregidas y las marcadas sin corregir, desglosadas por acción (corregidas, eliminadas, fusionadas, remapeadas, imputadas). Las marcadas, como las fechas futuras de R07, quedan en el catálogo con el motivo en su evento. Debajo, un gráfico de antes y después por regla. Cada tarjeta abre el explorador filtrado por esa regla.
- **Panel del LLM:** reseñas sin rating, textos inferidos, imputadas y sin resolver; distribución de las estrellas inferidas; calibración y acuerdo con la plantilla, cada una con su matriz de confusión; y el prompt de sistema con los ejemplos few-shot usados.
- **Explorador (detalle):** los eventos de auditoría paginados y filtrables por regla, entidad, acción o prefijo de id. Cada fila se despliega con el antes y el después del documento y, para L01, la confianza y la justificación del modelo.

Lo sirve el gateway con `GET /api/audit/summary` (la corrida) y `GET /api/audit/events` (los eventos). Antes de la primera publicación los dos responden `404 AUDIT_NOT_READY`.

## Motor de recomendaciones

El catálogo limpio tiene 19.141 películas, 60.206 reseñas y 2.000 usuarios: una densidad de ~0,15 % (~3 reseñas por película y ~30 por usuario). En ese régimen un filtrador colaborativo puro colapsa sobre unas pocas películas populares y el contenido puro repite sagas o un mismo director. El `recommender` (`services/recommender/app/`) implementa un **híbrido en dos etapas** servido desde memoria.

### Componentes y fusión

- **Prior bayesiano (`popularity.py`):** media ponderada `WR = v/(v+m)·R + m/(v+m)·C` (`m = 5`) combinando comunidad e IMDb (votos de IMDb topeados a 200 y escalados `×0,05` para no tapar los votos locales). Resuelve el arranque en frío de usuarios y películas sin reseñas.
- **Contenido por bloques (`content.py`):** *metadata soup* con géneros y directores ponderados `×2`, top-5 del reparto (cada nombre como token único con `_` para evitar colisiones), título y sinopsis; `TfidfVectorizer` con unigramas/bigramas, `min_df=2` y `max_features=50.000`. Los top-50 vecinos coseno se calculan en bloques de 256 filas, sin materializar nunca la matriz densa `N × N` (~1,5 GiB).
- **SVD (`collaborative.py`):** factorización matricial con `scikit-surprise` y selección de hiperparámetros por CV de 3 folds (`n_factors` en `[10, 20]`, `reg_all` en `[0.1, 0.2]`, `lr_all=0.01`, `n_epochs=40`). Los ratings imputados por L01 entran encogidos a mitad de distancia hacia la media global (`0,5`) para acotar el ruido de imputación. Los factores se exportan a arrays `numpy` para servir sin `surprise`.
- **Co-visualización (`collaborative.py`, `hybrid.py`):** coseno sobre la matriz binaria de votos positivos (`rating ≥ 4`) con soporte mínimo de 2 usuarios y *shrinkage* (`support / (support + 5)`), combinada con contenido en `blend_similar()` (peso hasta `0,5` según soporte) para los carruseles de películas similares.
- **Dos etapas, MMR y explicaciones (`hybrid.py`):**
  1. *Retrieval de candidatos (~300–400):* une top-150 por afinidad de contenido (sumando anclas con `rating ≥ 4` y penalizando `×0,5` lo valorado `≤ 2`), top-100 por SVD, top-30 populares en cada uno de los 3 géneros preferidos y top-50 populares globales, excluyendo las ya vistas.
  2. *Fusión adaptativa y re-ranking:* el peso de SVD crece con el historial del usuario (`α = 0,6 · n / (n + 10)`), el prior conserva `γ = 0,15` y el contenido toma `1 - α - γ`. Sobre el top-200 se aplica **MMR** (`λ = 0,75`) con coseno TF-IDF para diversificar la lista. Cada ítem devuelve una explicación trazable al componente dominante (*"Porque valoraste alto…"*, *"A usuarios con gustos parecidos les encantó"*, *"Mismo director…"*, *"Con…"*, *"La valoraron alto los mismos usuarios"*, *"Popular en…"*).

### Servicio en memoria, actualización online y degradación

- **Latencia y warm start:** el top-50 por usuario y top-20 de similares quedan precomputados en RAM y persistidos por versión de catálogo en el volumen `/models` (`state-v3.pkl`, `tfidf.npz`, `meta.json`). En warm start el servicio carga el artefacto sin reentrenar.
- **Arranque en frío (cold start):** el sistema bloquea recomendaciones hasta `catalog.cleaned` y el entrenamiento inicial (`INDEXING` → `READY`); los usuarios sin historial reciben el prior bayesiano (y con pocas reseñas `α(n)` prioriza contenido y popularidad), mientras que las películas sin reseñas entran igual por contenido TF-IDF y prior.
- **Actualización online:** al recibir `interaction.persisted` desde RabbitMQ, ejecuta **fold-in** en forma cerrada (ridge sobre los factores fijos de ítems) y recalcula el top-50 del usuario en milisegundos, sin bloquear requests. Cada 100 votos o 30 min corre un reentrenamiento completo en un proceso separado (`ProcessPoolExecutor`) con reemplazo atómico en memoria.
- **Tolerancia a fallos:** si `recommender` no responde, el gateway pasa a `DEGRADED` y sirve las más populares directo desde MongoDB (`fallback: true`, `model_version: null`).

### Evaluación offline y latencia

`docker compose run --rm recommender python -m app.eval` corre un split temporal 80/20 por usuario (el último 20 % cronológico de cada usuario queda en test) y compara todas las estrategias bajo las mismas métricas:

| Estrategia | Precision@10 | Recall@10 | NDCG@10 | Cobertura | Diversidad |
|---|---|---|---|---|---|
| azar | 0,0002 | 0,0004 | 0,0003 | 63,51 % | 0,990 |
| popularidad | 0,0015 | 0,0046 | 0,0034 | 0,06 % | 0,962 |
| contenido | 0,0006 | 0,0025 | 0,0015 | 28,09 % | 0,864 |
| svd | 0,0016 | 0,0045 | 0,0034 | 0,12 % | 0,992 |
| híbrido sin MMR | 0,0014 | 0,0038 | 0,0030 | 19,65 % | 0,896 |
| **híbrido** | **0,0012** | **0,0035** | **0,0028** | **18,98 %** | **0,956** |

| Predicción de rating (12.042 pares) | RMSE | MAE |
|---|---|---|
| media global | 0,8971 | 0,7558 |
| **SVD** | **0,7834** | **0,5882** |

Con 0,15 % de densidad, SVD mejora con claridad el error de rating (`RMSE 0,7834` vs. `0,8971`) pero en top-10 colapsa a 0,12 % del catálogo (y popularidad a 0,06 %). El híbrido mantiene NDCG@10 competitivo multiplicando la cobertura más de ×150 sobre SVD (`18,98 %`), y MMR sube la diversidad intra-lista de `0,896` a `0,956` casi sin pérdida de NDCG. *(Medido en la prueba en clon limpio del 30/11, sobre la curación completa con L01 imputando las 2.130 reseñas sin rating: 48.164 reseñas de entrenamiento, 12.042 de test y 1.924 usuarios con al menos una relevante `rating ≥ 4`. El comando anterior reproduce la tabla sobre cualquier corrida completa).*

**Latencia (`python scripts/bench_latency.py`, 500 requests por endpoint vía nginx, objetivo p95 < 100 ms):**
- Máquina de desarrollo (Ryzen 7 5700): p95 **5,2 ms** en recomendaciones por usuario y **6,5 ms** en similares.
- Notebook (Ryzen 5 4500U, Docker/WSL2): p95 **23,9 ms** en recomendaciones por usuario y **11,6 ms** en similares (0 errores).
- Clon limpio en la máquina de desarrollo, tras el cold start: p95 **6,2 ms** y **6,5 ms** (0 errores).

## Traducción multilingüe

Las sinopsis y las reseñas del catálogo están en inglés. La ficha de cada película se puede leer en español, portugués, francés, italiano o alemán.

- **Interfaz:** un selector global de idioma en el encabezado (se recuerda entre visitas) y, en la ficha, un botón "Ver en español / Ver original" que alterna con el texto del catálogo. Cada sinopsis y cada reseña aparece apenas llega su traducción, con un aviso de que la tradujo una IA.
- **Flujo:** la interfaz pide `POST /api/translate`, el gateway reenvía al `assistant` y este traduce con el mismo `llama3.2:3b`, una inferencia por texto distinto.
- **Caché:** cada traducción queda en `llm_cache` por texto e idioma. La primera vez la ficha de *The Godfather* tarda ~55 s; desde la caché, ~0,1 s.
- **Sin saturar Ollama:** la interfaz pide como máximo 3 textos a la vez y el `assistant` limita los pedidos al modelo con `LLM_CONCURRENCY`, así que una traducción cacheada no espera detrás de las inferencias en curso.
- **Bloqueo durante la curación:** en `CURATING` el selector y el botón quedan deshabilitados, y la API responde `503 CATALOG_NOT_READY`, para no competir con L01 por el modelo.
- **Errores:** si Ollama no responde, `503 LLM_UNAVAILABLE`; si la traducción tarda demasiado, `504 TRANSLATION_TIMEOUT`, y la interfaz reintenta una vez porque el `assistant` termina la inferencia y la deja en caché.

**Limitación: los títulos.** El prompt pide conservar los títulos y los nombres propios en el original, con un ejemplo por idioma. Los nombres de personas, personajes y lugares se respetan, pero `llama3.2:3b` a veces traduce el título cuando una sinopsis lo nombra, sobre todo al principio de una oración. Pasa en el 6,6 % de las sinopsis, las que contienen su título; ninguna reseña del dataset lo nombra. Se probaron otros prompts y reemplazar el título por un marcador, y ninguno mejoró (ADR 0001, actualización de traducción). Por eso la traducción es un intento sin garantía: lleva el aviso de IA y el original está siempre a un clic.

## Chat cinéfilo con RAG

Asistente conversacional en streaming (`POST /api/chat`) que responde sobre el catálogo limpio sin inventar títulos ni datos fuera de la base.

- **Interfaz:** botón flotante accesible en todas las vistas, con ejemplos rápidos, historial de hasta 6 turnos, indicador de etapa en tiempo real (*Analizando consulta… → Buscando en el catálogo… → Escribiendo respuesta…*), streaming token a token y tarjetas clicables que llevan a la ficha de cada película citada. Queda deshabilitado durante `CURATING` e `INDEXING` (`503 CATALOG_NOT_READY`).
- **Pipeline RAG en tres etapas (`services/assistant/app/chat/`):**
  1. *Extracción de intención (`prompts.py`):* `LlmClient.complete()` devuelve un esquema `ChatIntent` (`recommend`, `similar`, `compare`, `info` u `other`, géneros canónicos en inglés, rango de años, palabras clave en inglés para alinear con el índice TF-IDF, títulos, personas e idioma) con caché en `llm_cache`. Valida las entidades contra el mensaje y el historial reciente para descartar filtros alucinados por modelos chicos, y cae a un parser determinista (`fallback_intent`) si falla el JSON.
  2. *Retrieval combinado (`retriever.py`):* junta búsqueda semántica en `recommender` (`GET /search`), similares (`/similar/{id}`), perfil del usuario (`/recommendations/users/{id}`) y filtros estructurados sobre `dcicflix.movies` (géneros, década, reparto/dirección y resolución de títulos priorizando popularidad en IMDb). Selecciona hasta 8 candidatos compactos (con fichas más completas en `compare` e `info`) para respetar la ventana de 4.096 tokens de `llama3.2:3b`. Si `recommender` no responde, degrada a consultas directas sobre `dcicflix.movies`.
  3. *Generación en streaming SSE y citas verificadas (`pipeline.py`, `citations.py`):* el gateway hace proxy sin buffering (`text/event-stream`, `X-Accel-Buffering: no`, propagando `X-Request-ID`). El stream emite `event: status`, comentarios `: heartbeat` cada 15 s (evitan que nginx corte inferencias largas en CPU), `event: token`, `event: done` (con `movie_ids` y tarjetas `movies`) o `event: error`. El modelo recibe solo los candidatos recuperados y cierra con `CITED: 1, 3`, línea ocultada al vuelo por `CitationStreamFilter` y respaldada por coincidencia exacta de títulos para devolver únicamente IDs reales del catálogo.

## Verificación

Con el sistema levantado:

| Script / comando | Qué comprueba |
|---|---|
| `scripts/smoke_test.sh` | Que todos los servicios estén sanos y los endpoints principales respondan a través de nginx (usar `--no-up` tras un cold start o subir `SMOKE_WAIT_SECONDS`, cuyo default es 900 s) |
| `scripts/check_network_isolation.sh` | Que el frontend no resuelva ni alcance a Mongo y sí al gateway |
| `scripts/resilience_test.py` | Que ningún voto se pierda con el worker caído y RabbitMQ reiniciado |
| `scripts/bench_latency.py` | Latencia p95 de recomendaciones y similares, medida a través de nginx |
| `docker compose run --rm recommender python -m app.eval` | Evaluación offline reproducible del recomendador (tabla comparativa de estrategias, RMSE y MAE) |
