# ADR 0001 — Modelo LLM para la imputación de ratings (D3)

- **Estado:** aceptada
- **Fecha:** 15/11/2026
- **Decide:** A (datos y curación)

## Contexto

- En el crudo hay **928 reseñas con comentario y `rating: null`**. El agente de limpieza las completa con un LLM (regla L01, PLAN.md §6.3). Es un máximo: L01 corre al final del pipeline (§6.1), después de eliminar huérfanas, basura sin rating (D4) y votos duplicados, así que algunas no llegan a imputarse.
- El LLM corre local con Ollama, en CPU y dentro de Docker: los docentes no cargan API keys ni tienen por qué tener GPU.
- El mismo modelo (`LLM_MODEL`) lo usa el `assistant` para traducción y chat.
- El enunciado no fija un tiempo para el cold start. Sí exige que la señal de datos listos se emita **una vez concluida la limpieza** (§4.A.4), y la imputación de ratings es parte de la limpieza. El objetivo de ~10 min de PLAN.md §6.3 era propio y no se apoyaba en una medición.

## Metodología

Script reproducible: [`scripts/bench_llm.py`](../../scripts/bench_llm.py).

- **Fuente:** lee `dataset/reviews.json.gz` directo. Es lo mismo que importa el initdb (`mongoimport` sin transformar), así que no hace falta levantar Mongo.
- **Muestra:** estratificada por estrella con semilla fija (2026), solo reseñas con rating entero 1–5. Se le oculta el rating al modelo y se compara contra el real.
- **Exclusión:** 7.406 reseñas (≈ 13 % de las evaluables) declaran la nota en el texto ("A well-earned 4 stars"). Se excluyen: con ellas se mide si el modelo lee un número, no si interpreta el tono.
- **Prompt:** rúbrica de 1 a 5 y few-shot con una reseña real por estrella, elegida automáticamente y fuera de la muestra de evaluación.
- **Llamada:** API compatible con OpenAI de Ollama `0.40.13`, temperatura 0, salida con JSON schema `{rating, confidence, rationale}` y hasta 2 reintentos (igual que L01).
- **Hardware:** Ryzen 7 5700 (8 núcleos, 16 hilos), Docker con 8 GB asignados y sin GPU.
- **Proyección de L01:** 928 ÷ reseñas por segundo. Como 928 es un máximo, es una cota superior.

Para reproducir:

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d ollama
docker compose exec ollama ollama pull llama3.2:3b
python scripts/bench_llm.py --models llama3.2:3b --per-star 20 --concurrency 2 4
```

## Resultados

**1. Comparación de modelos** (50 reseñas, justificación de hasta 25 palabras):

| Modelo | Concurrencia | p50 | reseñas/s | L01 proyectado | Exacta | ±1 | MAE |
|---|---|---|---|---|---|---|---|
| qwen2.5:3b | 1 | 4,6 s | 0,21 | 73 min | 86 % | 100 % | 0,14 |
| qwen2.5:3b | 4 | 6,4 s | 0,54 | 28 min | 82 % | 100 % | 0,18 |
| qwen2.5:1.5b | 1 | 3,7 s | 0,26 | 59 min | 72 % | 98 % | 0,30 |
| qwen2.5:1.5b | 4 | 4,9 s | 0,72 | 21 min | 72 % | 98 % | 0,30 |
| llama3.2:3b | 1 | 4,4 s | 0,23 | 68 min | 88 % | 100 % | 0,12 |
| llama3.2:3b | 4 | 6,5 s | 0,55 | 28 min | 88 % | 100 % | 0,12 |

Ninguna respuesta tuvo JSON inválido ni necesitó reintento.

**2. Largo de la justificación** (50 reseñas, concurrencia 4):

| Justificación | Modelo | reseñas/s | L01 proyectado | Exacta | MAE |
|---|---|---|---|---|---|
| 25 palabras | llama3.2:3b | 0,55 | 28,1 min | 88 % | 0,12 |
| 8 palabras | llama3.2:3b | 0,63 | 24,4 min | 86 % | 0,16 |
| 3 palabras | llama3.2:3b | 0,63 | 24,5 min | 88 % | 0,14 |

Acortarla gana poco: la estructura JSON ya ocupa unos 20 de los ~30 tokens de cada respuesta, y a ~13 tokens/s la generación domina la latencia.

**3. Varias reseñas por pedido** (llama3.2:3b, 100 reseñas, solo devuelve ratings):

| Modo | Concurrencia | reseñas/s | L01 proyectado | Exacta | ±1 | MAE |
|---|---|---|---|---|---|---|
| 1 por pedido (8 palabras) | 4 | 0,58 | 26,4 min | 78 % | 99 % | 0,23 |
| Lote de 5 | 4 | 1,65 | 9,4 min | 61 % | 95 % | 0,47 |
| Lote de 10 | 4 | 3,49 | 4,4 min | 69 % | 95 % | 0,40 |

Con 100 reseñas, la exactitud de un pedido por reseña baja a 78 %: la muestra de 50 la sobreestimaba.

**4. Memoria de Ollama con `llama3.2:3b`** (`docker stats` con el modelo cargado):

| Pedidos en paralelo (`OLLAMA_NUM_PARALLEL`) | RAM |
|---|---|
| 1 | 2,5 GiB |
| 4 | 4,4 GiB |

PLAN.md §15 fija un presupuesto total de menos de 6 GB y D11 pide diseñar para 8 GB: con 4 pedidos en paralelo, Ollama solo ya ocupa casi todo el presupuesto.

## Decisión

- **Modelo:** `llama3.2:3b`.
- **Modo:** una reseña por pedido, con la salida `{rating, confidence, rationale}` y la justificación de hasta 25 palabras de PLAN.md §6.3. Acortarla gana solo ~4 min y empobrece lo que muestra `/audit`, que el enunciado pide explícitamente (§5, punto 3).
- **Concurrencia:** configurable entre 2 y 4, como dice PLAN.md §6.3. El valor por defecto se fija en M2, junto con L01, midiendo la memoria con todo el sistema levantado. Hasta entonces `OLLAMA_NUM_PARALLEL` solo se usa en `docker-compose.dev.yml`.
- **Orden:** L01 queda **dentro** de la curación, antes de `catalog.cleaned`, como dice PLAN.md §6.1.

## Consecuencias

- **El cold start dura bastante más que los 10 min supuestos.** En la máquina de la medición, L01 tarda como máximo ~28 min con 4 pedidos en paralelo, y más con 2 o con menos núcleos. El sistema sigue navegable y el progreso se ve en el banner y en `/audit` (lo que pide el enunciado). El README documenta el tiempo medido y los requisitos de hardware.
- **Si el hardware no alcanza,** queda la salida prevista en PLAN.md §2 y D2: apuntar `LLM_BASE_URL` a un proveedor externo compatible con OpenAI desde `.env`. Es opcional y nunca un requisito para levantar el sistema.
- **Exactitud esperada:** ~78 % exacta y 99 % con ±1 (100 reseñas, medida con justificación de 8 palabras; en la muestra de 50, la de 25 palabras rindió igual o mejor). Los errores son sistemáticos, de una sola estrella y hacia los extremos: con 2 estrellas el modelo responde 1 (12 de 20) y con 4 responde 5 (8 de 20). Ajustar la rúbrica para esas dos notas es lo primero que tiene que atacar la calibración de M2.
- **La exactitud sobre las reseñas nulas no se puede medir:** no tienen rating real con qué comparar. Por eso la calibración de M2 usa reseñas con rating conocido, y también tiene que excluir las que declaran la nota en el texto.
- **Contexto del modelo:** Ollama reporta 4096 tokens de contexto. Hoy cada pedido usa ~400 y ninguno se cortó, pero si se agranda el prompt o el few-shot hay que verificar que siga alcanzando con varios pedidos en paralelo.
- **Traducción y chat no se midieron.** Se verifican en M2. Si `llama3.2:3b` no rinde ahí, el assistant puede usar otro modelo con su propia variable, a costa de más RAM.

## Alternativas descartadas

- **`qwen2.5:3b`:** empata en exactitud con concurrencia 1, pero baja a 82 % con concurrencia 4.
- **`qwen2.5:1.5b`:** 72 % exacta y el doble de MAE, a cambio de ser apenas ~25 % más rápido.
- **Lotes de reseñas:** llegan a 4,4 min, pero bajan la exactitud y producen errores de varias estrellas (reseñas de 1 leídas como 5), probablemente por asignar el rating a la reseña equivocada dentro del array. Además se pierden la confianza y la justificación por reseña, que son la evidencia de `/audit`.
- **Imputar después de publicar el catálogo:** cumpliría los 10 min, pero emitiría la señal de datos listos con la limpieza sin terminar, en contra del enunciado (§4.A.4).
- **Justificación más corta (8 palabras):** ~24,5 min en lugar de ~28, a cambio de una evidencia más pobre en `/audit`.
