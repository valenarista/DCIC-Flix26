import { useTranslation } from "../../api/translate";
import { Badge } from "../../components/Badge";
import {
  LANGUAGE_NAMES,
  isTranslatable,
  toggleTarget,
  type Language,
  type TargetLang,
} from "../../lib/translate";
import { ApiError } from "../../api/http";

type TranslationState = "original" | "pending" | "translated" | "untranslated" | "error";

interface TranslatedText {
  /** Lo que se muestra: la traducción si llegó, el original en cualquier otro caso. */
  text: string | null;
  state: TranslationState;
  lang: TargetLang | null;
  error: unknown;
  retry: () => void;
}

/** Mientras la traducción no llega se sigue leyendo el original. */
export function useTranslatedText(text: string | null, lang: TargetLang | null): TranslatedText {
  const { data, error, isPending, refetch } = useTranslation(text, lang);
  const base = { lang, error, retry: () => void refetch() };

  if (lang === null || !isTranslatable(text)) return { ...base, text, state: "original" };
  if (error) return { ...base, text, state: "error" };
  if (isPending) return { ...base, text, state: "pending" };
  return data === null
    ? { ...base, text, state: "untranslated" }
    : { ...base, text: data, state: "translated" };
}

/** Aviso bajo un texto traducido: la traducción es un intento sin garantía (ADR 0001). */
export function TranslationNote({ translation }: { translation: TranslatedText }) {
  const { state, lang } = translation;
  if (state === "original" || lang === null) return null;

  return (
    <p className="mt-2 flex flex-wrap items-center gap-2 text-xs text-fog" aria-live="polite">
      {state === "pending" && <Badge>Traduciendo al {LANGUAGE_NAMES[lang]}…</Badge>}
      {state === "translated" && (
        <Badge tone="warn">Traducido al {LANGUAGE_NAMES[lang]} por IA</Badge>
      )}
      {state === "untranslated" && (
        <span>No hubo una traducción válida: se muestra el original.</span>
      )}
      {state === "error" && (
        <>
          <span className="text-alert">
            {translation.error instanceof ApiError
              ? translation.error.message
              : "No pudimos traducir este texto."}{" "}
            Se muestra el original.
          </span>
          <button
            type="button"
            onClick={translation.retry}
            className="font-semibold underline underline-offset-2 hover:text-bone"
          >
            Reintentar
          </button>
        </>
      )}
    </p>
  );
}

interface TranslationToggleProps {
  global: Language;
  shown: TargetLang | null;
  enabled: boolean;
  onChange: (shown: Language) => void;
}

/** Alterna la ficha entre el texto del catálogo y el idioma elegido (o español). */
export function TranslationToggle({ global, shown, enabled, onChange }: TranslationToggleProps) {
  const target = toggleTarget(global);

  return (
    <div className="mt-6 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
      <button
        type="button"
        disabled={!enabled}
        onClick={() => onChange(shown === null ? target : "original")}
        className="rounded-sm border border-edge px-3 py-1.5 font-semibold hover:border-tungsten disabled:cursor-not-allowed disabled:opacity-50 disabled:hover:border-edge"
      >
        {shown === null ? `Ver en ${LANGUAGE_NAMES[target]}` : "Ver original"}
      </button>
      {!enabled && (
        <span className="text-fog">La traducción se habilita cuando termina la curación.</span>
      )}
    </div>
  );
}
