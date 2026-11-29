# Plan de prueba en clon limpio — DCIC-Flix26 (M3 → Entrega `v1.0`)

Protocolo ejecutable de aceptación pre-entrega ([`PLAN.md §14`](../PLAN.md#14-checklist-de-aceptación-pre-entrega)), diseñado como **simulacro completo de la evaluación de la cátedra** ([`enunciado.md §2 y §10`](../enunciado.md)).

> Se ejecuta **dos veces**: primero en el congelamiento de **M3 (sábado 05/12/2026)** y de nuevo el **lunes 07/12/2026** tras cualquier bugfix, antes de crear el tag `v1.0` (límite: **martes 08/12/2026 23:59**).

---

## 1. Relación con la evaluación de la cátedra

Esta prueba reproduce exactamente lo que hacen los docentes (clonar el repo sin `.env` ni caché y ejecutar `docker compose up --build`), y además suma los scripts automatizados, la evaluación offline sobre L01 completo y el reset `down -v`:

| Criterio de rúbrica (`enunciado.md §10`) | Peso | Qué valida esta prueba |
|---|---:|---|
| **Orquestación y redes en Docker** | 20 % | `docker compose up --build` sin pasos manuales; cold start (`CURATING` → `INDEXING` → `READY`) con bloqueo en UI y API; warm start `< 10 s`; `check_network_isolation.sh`; `down -v`. |
| **Agente de limpieza e integración LLM** | 25 % | Curación completa con `llama3.2:3b` (sin `L01_TEXT_LIMIT`); postcondiciones en `/audit` (0 huérfanas, 0 duplicados, 0 `UNCLASSIFIED`); métricas macro, detalle antes/después, calibración y justificaciones L01. |
| **Motor de recomendaciones** | 25 % | `bench_latency.py` (p95 `< 100 ms` vía nginx); `python -m app.eval` sobre L01 completo; cold start y degradación controlada (`DEGRADED` → `READY`). |
| **Frontend, UX y funciones LLM** | 20 % | Recorrido completo en navegador (catálogo, filtros, ficha, pósters fallback, selector `usr_0001`–`usr_2000`, voto + reseña, traducción multilingüe, Chat Cinéfilo RAG con `llama3.2:3b`, vista responsiva). |
| **Mensajería asincrónica (RabbitMQ)** | 5 % | `resilience_test.py`: 50 votos con `ingest-worker` caído y reinicio de `rabbitmq`, 0 pérdida, 0 duplicados, 0 DLQ, reconexión automática del consumidor. |
| **Calidad y consistencia del código** | 5 % | CI 100 % verde en `main`, `README.md` verificado contra el sistema real, `dataset/` intacto, 0 `TODO`/`print`/`console.log`/`:latest`. |

---

## 2. Requisitos y preparación del clon limpio (Fase 0)

**Requisitos de la máquina:**

- Docker Engine ≥ 25 con Compose v2 y **≥ 8 GB RAM asignados a Docker** (el stack completo con `llama3.2:3b` ocupa ~5,9 GiB; no correr esta prueba en una máquina con Docker topeado en 3,5 GiB).
- Python 3.12 (solo biblioteca estándar para los scripts `.py`), `curl` y shell POSIX (`sh` en Linux/macOS o Git Bash en Windows).
- Puerto `8080` libre y conexión a internet para descargar imágenes base y `llama3.2:3b` en el primer arranque.
- **Estado de `main`:** confirmar que el **PR #44** (`fix/audit-rule-cards`) ya esté mergeado en `main` antes de clonar.

**Pasos de limpieza y clonado:**

```bash
# 1. Asegurar que no queden contenedores ni volúmenes de corridas previas de dcicflix26
docker ps -a --filter "name=dcicflix26"
docker volume ls --filter "name=dcicflix26"
# Si existen de otro directorio, eliminar contenedores y los 4 volúmenes dcicflix26_*.
# Para simular máquina sin caché de build:
docker builder prune -af

# 2. Clonar limpio en un directorio temporal dedicado
git clone https://github.com/valenarista/DCIC-Flix26.git dcic-flix26-clean-test
cd dcic-flix26-clean-test

# 3. Confirmar commit HEAD y ausencia de .env / docker-compose.override.yml
git log -n 3 --oneline
ls -la .env docker-compose.override.yml 2>/dev/null || echo "OK: sin .env ni override"
```

---

## 3. Cold start completo y bloqueo transitorio (Fase 1)

Levantar el sistema con el único comando de evaluación, anotando la hora de inicio:

```bash
date
docker compose up --build -d
```

Se puede seguir el avance en otra terminal con `docker compose logs -f curator recommender gateway` (en CPU con `llama3.2:3b` tarda ~25–30 min según el procesador).

### 3.1 Verificaciones durante `CURATING` (antes de que termine L01)

1. **Interfaz en <http://localhost:8080>:**
   - El catálogo carga sobre los datos crudos: películas, pósters (y placeholder cuando el póster está roto), búsqueda y filtros básicos funcionan.
   - Al entrar a una ficha (`/movies/<id>`), se ven sinopsis y reseñas previas de la comunidad.
   - El **banner de estado** muestra el progreso en vivo de la curación (`Curando el catálogo (X/842)`).
   - "Recomendadas para vos", "Películas similares", formulario de voto+reseña, selector/toggle de traducción y widget de chat aparecen **bloqueados** con explicación clara.
2. **Segunda capa de bloqueo en la API (`503 CATALOG_NOT_READY`):**
   ```bash
   curl -i "http://localhost:8080/api/recommendations/users/usr_0001?k=5"
   curl -i -X POST http://localhost:8080/api/interactions \
     -H "Content-Type: application/json" \
     -d '{"user_id":"usr_0001","movie_id":"573a1390f29313caabcd4135","rating":5,"text":"Prueba de bloqueo durante curación."}'
   ```
   Ambos deben responder **`503`** con header `Retry-After` y cuerpo `{"error": {"code": "CATALOG_NOT_READY", ...}}`.
3. **Auditoría en vivo:** abrir <http://localhost:8080/audit> por URL directa y verificar que muestra el progreso paso a paso durante `CURATING` (y que no existe ningún enlace a `/audit` en la navegación pública).

### 3.2 Transición automática `CURATING` → `INDEXING` → `READY`

- Mantener abierta la pestaña del navegador **sin recargar**.
- Confirmar que al terminar `curator` pasa a `INDEXING` (se habilita traducción; recomendaciones y votos siguen bloqueados mientras entrena `recommender`).
- Confirmar que al terminar `recommender` pasa solo a **`READY`**, desaparece el banner y se habilitan recomendaciones, votos y chat **sin recargar la página**.
- **Registrar los tiempos medidos:**
  - Tiempo total a `READY`: `___ min` (desglosado: init+modelo / curación+L01 / entrenamiento del recomendador).
  - Confirmar con `docker compose ps -a`: `ollama-init` y `curator` en `Exited (0)` y los otros 8 servicios en `Up (healthy)`.

---

## 4. Suite automatizada y evaluación offline (Fase 2)

> Correr **`bench_latency.py`** y **`python -m app.eval`** **antes** que `resilience_test.py` para medir el catálogo y el modelo puros recién entrenados.

```bash
# 1. Smoke test a través de nginx (usar --no-up porque el sistema ya está en READY)
sh scripts/smoke_test.sh --no-up

# 2. Aislamiento de red (frontend no resuelve ni alcanza mongo, sí alcanza gateway)
sh scripts/check_network_isolation.sh

# 3. Latencia p95 vía nginx (objetivo: p95 < 100 ms, 0 errores en 1.000 requests)
python scripts/bench_latency.py

# 4. Evaluación offline reproducible sobre L01 completo (guardar la tabla Markdown)
docker compose run --rm recommender python -m app.eval

# 5. Resiliencia de RabbitMQ (50 votos con worker caído + 2 reinicios de rabbitmq)
python scripts/resilience_test.py
```

**Criterio de aprobación:** los 5 comandos terminan con **exit code `0`** y **0 errores**. Guardar la tabla de `app.eval` y los p95 de `bench_latency.py` para actualizar [`README.md`](../README.md) (y retirar la salvedad de `L01_TEXT_LIMIT=20`).

---

## 5. Recorrido funcional completo en navegador (Fase 3)

Probar en <http://localhost:8080> simulando la revisión docente:

1. **Catálogo y navegación (`/`):**
   - Búsqueda por título, filtro por género, rango de años, ordenamiento y paginación.
   - Comprobar placeholder limpio (título + año) en películas con póster roto.
   - Comprobar en DevTools vista móvil (~375 px) y escritorio: buscador, filtros y carruseles usables sin desbordes.
2. **Selector de usuario y recomendaciones:**
   - Elegir un usuario con historial (ej. `usr_0042`), verificar que cambia el carrusel **"Recomendadas para vos"** con explicaciones trazables, recargar y confirmar que se recuerda la selección.
   - Entrar a una ficha (`/movies/<id>`) y verificar ficha técnica, reseñas históricas paginadas y carrusel **"Películas similares"** con explicaciones.
3. **Voto + reseña asincrónica:**
   - Enviar voto (1–5 estrellas) + reseña (≥ 10 caracteres): confirmar transición **pendiente → publicada** y aparición en el listado.
   - Recargar la ficha y editar el voto del mismo usuario: confirmar precarga y **upsert** sin duplicar la reseña.
4. **Auditoría oculta (`/audit`):**
   - Confirmar acceso por URL directa y ausencia de enlace en la navegación.
   - Verificar **postcondiciones**: `19.141` películas, `60.206` reseñas, **0 huérfanas**, **0 votos duplicados**, **0 `UNCLASSIFIED`**.
   - Verificar tarjetas de reglas (incluyendo las notas de `R02` —23 eliminadas antes— y `R07` —1 eliminada antes— del PR #44) y gráfico antes vs. después.
   - Verificar panel del LLM: imputadas, distribución de estrellas, calibración + acuerdo de plantilla + matrices de confusión y prompt few-shot.
   - Abrir el explorador, filtrar por `L01` y desplegar una fila para ver diff antes/después, confianza y justificación.
5. **Traducción multilingüe:**
   - Abrir la ficha de *The Godfather* (u otra con `fullplot` y reseñas), activar **"Ver en español"** (o cambiar el selector global de idioma).
   - Verificar aparición progresiva de traducciones, aviso de IA, ausencia de acentos corruptos y alternancia a **"Ver original"**.
   - Repetir la lectura y confirmar respuesta casi instantánea desde `llm_cache`.
6. **Chat Cinéfilo con RAG (`llama3.2:3b`):**
   - Probar las 3 consultas de aceptación (verificando etapas *Analizando consulta… → Buscando en el catálogo… → Escribiendo respuesta…*, streaming token a token y tarjetas clicables que conservan el chat al navegar):
     1. *"Recomendame una película de ciencia ficción de los 90 con un giro inesperado"* → solo títulos de los 90 presentes en el catálogo, títulos originales exactos y tarjetas clicables.
     2. *"¿Qué tienen en común Inception e Interstellar?"* → comparación basada en el contexto (director, géneros, tramas) y tarjetas de ambas.
     3. Consulta por un título que **no** está en el catálogo (ej. *"¿Tenés Dune: Part Two de 2024?"*) → aclara que no está en el catálogo y **no inventa** títulos ni tarjetas.

---

## 6. Degradación controlada, warm start y reset (Fases 4 y 5)

### 6.1 Degradación del recomendador (`DEGRADED` → `READY`)

```bash
docker compose stop recommender
# En el navegador: comprobar banner DEGRADED ("El recomendador no responde..."),
# carruseles con fallback a populares y chat funcionando en modo degradado sobre Mongo.
docker compose start recommender
# En pocos segundos vuelve solo a READY.
```

### 6.2 Warm start (`< 10 s`)

Repetir 2–3 veces para confirmar estabilidad (en Bash / Git Bash):

```bash
docker compose down
START=$(date +%s)
docker compose up -d
until curl -sf http://localhost:8080/api/status | grep -q '"phase":"READY"'; do sleep 0.5; done
echo "Warm start a READY en $(( $(date +%s) - START )) s"

# Confirmar que el curator NO reprocesó y que el recommender cargó desde /models
docker compose logs curator
docker compose logs recommender | tail -n 15
```

- **Criterio:** `< 10 s` a `READY`, sin pasar por `DEGRADED`, y log de `curator` confirmando que el catálogo ya estaba saneado.

### 6.3 Vuelta a cold start (`down -v`)

```bash
docker compose down -v
docker compose up -d
until curl -sf http://localhost:8080/api/status; do sleep 2; done
```

- **Criterio:** `/api/status` responde `phase: "CURATING"` y `curator` reinicia diagnóstico y saneamiento desde cero sobre volúmenes vacíos. Una vez confirmado, se puede cerrar con `docker compose down -v`.

---

## 7. Cierre de M3 y entrega final `v1.0` (Fase 6)

1. Si aparece algún bug en las fases 1–5, abrir PR `fix/...` (del 06 al 08/12 **solo bugfixes**).
2. Abrir un PR final de documentación para:
   - Actualizar la tabla de `app.eval` y tiempos en [`README.md`](../README.md) con la corrida sobre L01 completo (quitando la nota de `L01_TEXT_LIMIT=20`).
   - Tildar todas las casillas de [`PLAN.md §14`](../PLAN.md#14-checklist-de-aceptación-pre-entrega) (con tiempos medidos) y los ítems finales de Integrante C en [`PLAN.md §12.3`](../PLAN.md#123-tareas-por-integrante).
3. Repetir la corrida de validación el **07/12** sobre el `main` definitivo.
4. Con CI en verde y toda la checklist completa, crear y pushear el tag antes del **08/12/2026 23:59**:
   ```bash
   git checkout main && git pull --ff-only
   git tag -a v1.0 -m "Entrega final DCIC-Flix26"
   git push origin v1.0
   ```
