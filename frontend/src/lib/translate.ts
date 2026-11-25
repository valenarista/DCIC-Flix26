/** Idiomas de traducción (D7) y reglas de qué se muestra en cada caso (PLAN.md §8). */

export type TargetLang = "es" | "pt" | "fr" | "it" | "de";
export type Language = "original" | TargetLang;

export const LANGUAGE_NAMES: Record<TargetLang, string> = {
  es: "español",
  pt: "portugués",
  fr: "francés",
  it: "italiano",
  de: "alemán",
};

export const TARGET_LANGS = Object.keys(LANGUAGE_NAMES) as TargetLang[];

const DEFAULT_TARGET: TargetLang = "es";

// El mismo límite que valida el contrato (`MAX_SOURCE_LENGTH`): un texto más largo ni se pide.
const MAX_SOURCE_LENGTH = 10_000;

export function isLanguage(value: unknown): value is Language {
  return value === "original" || TARGET_LANGS.includes(value as TargetLang);
}

/** Lo que el toggle de la ficha cambia respecto del idioma global, solo mientras ese global
 * sea el mismo con el que se tocó: si el usuario cambia el selector, manda el selector. */
export interface LanguageOverride {
  global: Language;
  shown: Language;
}

/** El idioma en que se ve la ficha: null es el texto del catálogo. */
export function shownLanguage(
  global: Language,
  override: LanguageOverride | null,
  enabled: boolean,
): TargetLang | null {
  if (!enabled) return null;
  const shown = override?.global === global ? override.shown : global;
  return shown === "original" ? null : shown;
}

/** A qué idioma traduce el toggle: el global si hay uno elegido, español si no. */
export function toggleTarget(global: Language): TargetLang {
  return global === "original" ? DEFAULT_TARGET : global;
}

export function isTranslatable(text: string | null): text is string {
  return text !== null && text.trim() !== "" && text.length <= MAX_SOURCE_LENGTH;
}
