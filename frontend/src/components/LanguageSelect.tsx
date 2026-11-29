import { LANGUAGE_NAMES, TARGET_LANGS, isLanguage } from "../lib/translate";
import { useLanguage } from "../state/language";
import { useSystemStatus } from "../state/status";

/** Selector global de idioma: las fichas se abren traducidas al elegido. */
export function LanguageSelect() {
  const { language, selectLanguage } = useLanguage();
  const { status } = useSystemStatus();
  const enabled = status?.features.translation ?? false;

  return (
    <label
      className="flex items-center gap-2 text-sm"
      title={enabled ? undefined : "La traducción se habilita cuando termina la curación"}
    >
      <span className="text-fog">Idioma</span>
      <select
        value={language}
        disabled={!enabled}
        onChange={(event) => {
          if (isLanguage(event.target.value)) selectLanguage(event.target.value);
        }}
        className="rounded-sm border border-edge bg-panel/80 px-2 py-1.5 font-semibold capitalize transition-colors hover:border-fog focus:border-tungsten disabled:cursor-not-allowed disabled:opacity-50"
      >
        <option value="original">Original</option>
        {TARGET_LANGS.map((lang) => (
          <option key={lang} value={lang}>
            {LANGUAGE_NAMES[lang]}
          </option>
        ))}
      </select>
    </label>
  );
}
