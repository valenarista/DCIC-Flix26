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

## Actualización (25/11/2026): cuántas inferencias hace L01

La proyección de arriba suponía 928 inferencias. Con el pipeline completo, las reseñas que llegan a L01 son **2.130**: las 928 nulas del crudo más las que R06 deja en `null` por tener un rating fuera de 1–5 y texto válido (lo fija `test_pipeline.py`). Una por pedido serían ~65 min con 4 pedidos en paralelo.

El dataset repite textos de plantilla: esas 2.130 reseñas tienen solo **842 textos distintos** después de normalizar espacios y mayúsculas. L01 consulta al modelo una vez por texto y le asigna el resultado a todo el grupo, con un evento de auditoría por reseña (`text_hash`, `group_size` y `representative` en la evidencia). Al modelo le llega el mismo texto que antes, así que la exactitud medida sigue valiendo. Con 4 en paralelo, 842 ÷ 0,55 por segundo da **~26 min**.

838 de esos 842 textos también aparecen en reseñas calificadas, siempre con el mismo rating. No se usan para imputar, porque el enunciado pide que lo haga el LLM. Sí se usan para medirlo: `audit_runs.imputation.template_agreement` compara lo que infiere el modelo con ese rating. Por la misma razón, el few-shot y la muestra de calibración excluyen los textos que hay que imputar.

### Ajuste de la rúbrica y calibración

La primera calibración dio 66 % de exactitud. Para probar rúbricas sin inflar la métrica que se reporta, armé una **muestra de ajuste** con otra semilla, sin superponerse con la de calibración: 94–96 reseñas con rating conocido, `llama3.2:3b`, 4 pedidos en paralelo.

| Variante | Exacta | ±1 | MAE |
|---|---|---|---|
| Rúbrica actual (v1), 1 ejemplo por estrella | 57 % | 89 % | 0,54 |
| Criterios explícitos para 2 (algún elogio) y 4 (alguna reserva) | 56 % | 85 % | 0,58 |
| Criterios + justificación antes del rating en el JSON | 53 % | 86 % | 0,60 |
| v1 con 2 ejemplos por estrella | 54 % | 87 % | 0,59 |
| v1 con 3 ejemplos por estrella | 57 % | 89 % | 0,53 (5× más lenta, con timeouts) |

Ninguna variante mejora a v1, así que **el prompt queda en v1** (`PROMPT_VERSION = 1`).

Al revisar los errores apareció la causa real: casi todos los de 3, 4 y 5 estrellas son reseñas que empiezan con *"Update: Changed my mind after rewatching."*. El dataset antepone esa frase a un texto de otra plantilla y le deja un rating que contradice el texto, por ejemplo *"an instant classic"* con 3 estrellas. Son solo 222 de 56.780 reseñas calificadas, y **ninguna de las 2.130 a imputar**. Como cada una tiene un texto único, dominaban la muestra de 3 y 4 estrellas, porque la calibración se queda con un ejemplo por texto y saca los de plantilla que se imputan. La calibración las excluye, igual que a las que declaran la nota en el texto. El few-shot no cambia, porque sigue siendo el prompt medido.

**Calibración resultante** (97 reseñas, ~2 min): **86 % exacta, 100 % con ±1, MAE 0,14**. 1, 3 y 5 estrellas no tienen errores. Lo que queda son errores de una estrella en las notas vecinas: 2 → 1 (9 de 20) y 4 → 5 (5 de 17). En esas plantillas el tono de 1 y 2, y el de 4 y 5, es casi el mismo, y las rúbricas probadas no lo resolvieron.

### Corrida completa (25/11/2026)

La corrida usó el compose de entrega, concurrencia 2 y la misma máquina de la medición. 20 de los 842 textos ya estaban en `llm_cache`.

- **L01: 24,9 min** para 822 textos, unos 0,55 textos por segundo. Es lo mismo que daban 4 pedidos en paralelo en el benchmark: en esta CPU el cuello es el cómputo, y pasar de 2 a 4 no acelera. La curación completa tardó 25 min.
- **2.130 de 2.130 reseñas imputadas**, ninguna sin resolver y ningún JSON inválido.
- **Acuerdo con la plantilla** (838 textos): **86,5 % exacta, 100 % con ±1, MAE 0,13**. Coincide con la calibración, y tiene más peso porque mide justo los textos que se imputaron. Los errores son los mismos: 2 → 1 (57 de 133) y 4 → 5 (54 de 265).
- **Memoria:** Ollama ocupó 3,9 GiB con 2 pedidos en paralelo, en una sola medición a mitad de corrida. Gateway, recommender, assistant y frontend no estaban levantados.

**Concurrencia por defecto: 2** (`LLM_CONCURRENCY`, que fija a la vez `OLLAMA_NUM_PARALLEL` y la del curator). Rinde lo mismo que 4 y usa menos memoria. Falta medir la RAM con todo el sistema levantado.

## Actualización (25/11/2026): traducción

PLAN.md §8 pide que la traducción preserve títulos y nombres propios. Con `llama3.2:3b` los nombres de personas, personajes y lugares se respetan, pero **los títulos no se pueden garantizar**. La traducción queda como un intento sin garantía.

### Dónde aparece el problema

- **Reseñas:** ninguna de las 58.910 reseñas con texto del dataset nombra el título de su película. Son textos de plantilla genéricos ("Competently made, yet somewhat forgettable…"). El riesgo queda solo en las reseñas que escriban los usuarios.
- **Plots:** 1.262 de 19.001 (6,6 %) contienen su título exacto, respetando mayúsculas. En 462 el título está al principio de una oración. Sin respetar mayúsculas la cuenta sube, pero son falsos positivos: "hotel maid" en *Hotel*, "hybrid seed corn" en *Hybrid*.

### Variantes probadas

Muestra: 12 de esos plots (6 con el título al inicio de oración y 6 en el medio), los 5 idiomas, temperatura 0 y concurrencia 2. Fueron 180 inferencias en 8,5 min. La medición se hizo una vez con un script fuera del repo; con 12 textos, los porcentajes son orientativos.

| Variante | Título intacto | Al inicio de oración | En el medio |
|---|---|---|---|
| Prompt con la regla y un ejemplo por idioma (v2) | 34/60 | 11/30 | 23/30 |
| Título reemplazado por `[T1]` y restaurado después | 34/60 | 5/30 | 29/30 |
| Título entre `<title>` y `</title>` | 19/60 | 0/30 | 19/30 |

- **v1 → v2:** v1 solo decía "no traduzcas los títulos". Devolvía "El Padrino", "Der Godfather" e incluso "Le Père Noël" para *The Godfather*. v2 agrega que el título queda en el idioma original aunque exista uno oficial, y un ejemplo por idioma con *Singin' in the Rain*. Sobre los mismos textos de prueba, v1 y v2 fallan igual: el límite es el modelo, no la redacción.
- **Marcadores:** al inicio de la oración el modelo descarta el marcador y pone un pronombre ("Es un hombre vil…"). Además, el texto del título muchas veces es un nombre: en *Paris Trout*, *Dheepan*, *Gleason* o *Peter Pan* el plot habla del personaje, y en *Nebraska* del lugar. Al taparlo, el modelo pierde de quién se habla, y *Devil* termina en "el Devil" en lugar de "el Diablo". Con verificación (descartar la traducción si falta el marcador), el 43 % de esos plots quedaría sin traducir.
- **Fallos de v2:** son títulos traducidos ("La fórmula", "La deuda", "Mesas Separadas") y algún error de contenido ("Elizabeth I" → "Isabel II"). En algunas salidas aparecen caracteres corruptos ("Parøs").

### Decisión

- **Prompt v2** (`PROMPT_VERSION = 2` en `services/assistant/app/translate/translator.py`), sin marcadores.
- La traducción es un intento sin garantía. En el peor caso, un título sale traducido en el 6,6 % de los plots que lo nombran. El original siempre está a un clic, porque el toggle vuelve al texto del catálogo.
- **Latencia:** ~10 s por pedido de 3 textos con el modelo cargado, ~40 s si además hay que cargarlo y 0 s si sale de `llm_cache`. La concurrencia contra Ollama la acota `LlmClient` (`LLM_CONCURRENCY`), así que una respuesta cacheada no espera a las inferencias en curso.

### Consecuencias

- La sección de traducción del README (M3) tiene que explicar la limitación y remitir a esta actualización.
- La salida, si hiciera falta, es la que ya preveían las consecuencias de arriba: un modelo más grande solo para el assistant, con su propia variable. No se midió. Antes de adoptarlo hay que medir la latencia por texto en CPU y la RAM, porque convive con el modelo del curator.

## Actualización (27/11/2026): acentos corruptos en la traducción

Revisando la ficha en el navegador, la sinopsis de *The Godfather* en portugués decía "comeÇa" y "favor«vel" en lugar de "começa" y "favorável". Son los mismos "caracteres corruptos" que la actualización anterior había visto en "Parøs".

**Causa.** No la produce el código: aparece igual pidiéndole a Ollama directo, sin pasar por la caché, el gateway ni la interfaz. Con la salida forzada a JSON (con JSON schema o con `json_object`), el modelo escribe las letras acentuadas como escapes de JSON y a veces elige mal el código: `\u00ab` («) en lugar de `\u00e1` (á), o la mayúscula `\u00c7` (Ç) en lugar de `\u00e7` (ç). Sin JSON escribe los caracteres directamente y no se equivoca. Pedirle en el prompt que no use escapes no cambia nada: 16 escapes contra 17 en 15 traducciones.

**Medición.** 8 textos (la sinopsis de *The Godfather*, dos reseñas y cinco sinopsis que nombran su título) en los 5 idiomas: 40 traducciones por variante, temperatura 0 y concurrencia 2. Se hizo una vez con un script fuera del repo.

| Variante | Escapes de JSON | Caracteres corruptos | Comillas, etiquetas o notas | Título intacto |
|---|---|---|---|---|
| v2: salida JSON | 47 | 4 (en 3 textos) | 0 | 19/30 |
| v3: texto plano | 0 | 0 | 0 | 19/30 |

Además, el texto plano traduce mejor el mismo texto: "levando à insolência… o sucessor favorável" contra "levando a impudicção… o sucessoiro favor«vel".

**Decisión.** El assistant pide la traducción en texto plano (`LlmClient.complete_text`, que comparte reintentos, caché y concurrencia con `complete`). El prompt pasa a v3 (`PROMPT_VERSION = 3`): mismas reglas sobre títulos y nombres, más la instrucción de responder solo con la traducción. Subir la versión deja sin uso las traducciones v2 de `llm_cache`. L01 sigue con JSON, porque necesita `rating`, `confidence` y `rationale` por separado, y la justificación es en inglés.

## Alternativas descartadas

- **`qwen2.5:3b`:** empata en exactitud con concurrencia 1, pero baja a 82 % con concurrencia 4.
- **`qwen2.5:1.5b`:** 72 % exacta y el doble de MAE, a cambio de ser apenas ~25 % más rápido.
- **Lotes de reseñas:** llegan a 4,4 min, pero bajan la exactitud y producen errores de varias estrellas (reseñas de 1 leídas como 5), probablemente por asignar el rating a la reseña equivocada dentro del array. Además se pierden la confianza y la justificación por reseña, que son la evidencia de `/audit`.
- **Imputar después de publicar el catálogo:** cumpliría los 10 min, pero emitiría la señal de datos listos con la limpieza sin terminar, en contra del enunciado (§4.A.4).
- **Justificación más corta (8 palabras):** ~24,5 min en lugar de ~28, a cambio de una evidencia más pobre en `/audit`.
