import { useQuery } from "@tanstack/react-query";
import { createLimiter } from "../lib/limiter";
import { isTranslatable, type TargetLang } from "../lib/translate";
import { ApiError, postJson } from "./http";

interface TranslateResponse {
  target_lang: TargetLang;
  items: { key: string; text: string }[];
}

// Un pedido por texto para mostrar cada uno apenas llega. Con pocos en vuelo quedan
// conexiones libres para el resto de la página, y uno que sale de `llm_cache` no queda
// detrás de muchos que esperan a Ollama.
const MAX_IN_FLIGHT = 3;
const inFlight = createLimiter(MAX_IN_FLIGHT);

/** El texto traducido, o null si el modelo no dio una traducción válida (PLAN.md §8). */
export async function fetchTranslation(
  text: string,
  lang: TargetLang,
  signal?: AbortSignal,
): Promise<string | null> {
  const response = await inFlight(
    () =>
      postJson<TranslateResponse>(
        "/api/translate",
        { items: [{ key: "text", text }], target_lang: lang },
        signal,
      ),
    signal,
  );
  return response.items.find((item) => item.key === "text")?.text ?? null;
}

/** `lang` null es el texto original: no se pide nada. */
export function useTranslation(text: string | null, lang: TargetLang | null) {
  return useQuery({
    queryKey: ["translation", lang, text],
    enabled: lang !== null && isTranslatable(text),
    queryFn: ({ signal }) => fetchTranslation(text!, lang!, signal),
    staleTime: Infinity,
    // Si el gateway cortó por tiempo, el assistant termina la inferencia y la deja en caché:
    // un reintento suele resolverse al instante. Otros errores se muestran con su botón.
    retry: (failures, error) =>
      failures < 1 && error instanceof ApiError && error.code === "TRANSLATION_TIMEOUT",
  });
}
