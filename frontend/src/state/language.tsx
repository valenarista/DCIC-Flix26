import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from "react";
import { isLanguage, type Language } from "../lib/translate";

interface LanguageContextValue {
  language: Language;
  selectLanguage: (language: Language) => void;
}

const STORAGE_KEY = "dcicflix.language";

const LanguageContext = createContext<LanguageContextValue | null>(null);

function loadLanguage(): Language {
  try {
    const stored = localStorage.getItem(STORAGE_KEY);
    return isLanguage(stored) ? stored : "original";
  } catch {
    // Sin localStorage la app anda igual, sin recordar (como el usuario activo).
    return "original";
  }
}

/** Idioma en que se leen sinopsis y reseñas. Se recuerda entre visitas. */
export function LanguageProvider({ children }: { children: ReactNode }) {
  const [language, setLanguage] = useState(loadLanguage);

  const selectLanguage = useCallback((next: Language) => {
    setLanguage(next);
    try {
      localStorage.setItem(STORAGE_KEY, next);
    } catch {
      // Ver loadLanguage.
    }
  }, []);

  const value = useMemo(() => ({ language, selectLanguage }), [language, selectLanguage]);
  return <LanguageContext value={value}>{children}</LanguageContext>;
}

export function useLanguage(): LanguageContextValue {
  const value = useContext(LanguageContext);
  if (!value) throw new Error("useLanguage se usa dentro de LanguageProvider");
  return value;
}
