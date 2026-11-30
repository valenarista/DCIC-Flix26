import { useEffect, useRef, useState, type FormEvent } from "react";
import { useNavigate, useSearchParams } from "react-router";

const TYPING_DELAY_MS = 350;

function homeUrl(q: string): string {
  return q ? `/?q=${encodeURIComponent(q)}` : "/";
}

/** Búsqueda por título: filtra el catálogo mientras se escribe y desde cualquier página. */
export function SearchBox() {
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const urlQuery = params.get("q") ?? "";
  // Lo escrito y todavía no reflejado en la URL; null cuando manda la URL.
  const [draft, setDraft] = useState<string | null>(null);
  const timer = useRef<number | undefined>(undefined);
  const inputRef = useRef<HTMLInputElement>(null);

  if (draft !== null && draft === urlQuery) setDraft(null);

  useEffect(() => () => window.clearTimeout(timer.current), []);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== "/" || event.ctrlKey || event.metaKey || event.altKey) return;
      const target = event.target as HTMLElement | null;
      if (
        target &&
        (target.tagName === "INPUT" ||
          target.tagName === "TEXTAREA" ||
          target.tagName === "SELECT" ||
          target.isContentEditable)
      ) {
        return;
      }
      event.preventDefault();
      inputRef.current?.focus();
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, []);

  const search = (q: string) => {
    window.clearTimeout(timer.current);
    navigate(homeUrl(q.trim()), { replace: true });
  };

  const value = draft ?? urlQuery;

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    search(value);
  };

  const clear = () => {
    setDraft("");
    search("");
    inputRef.current?.focus();
  };

  return (
    <form
      role="search"
      onSubmit={onSubmit}
      className="group relative order-last w-full sm:order-none sm:w-auto sm:min-w-0 sm:max-w-md sm:flex-1"
    >
      <svg
        aria-hidden="true"
        viewBox="0 0 20 20"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.75"
        className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-fog transition-colors group-focus-within:text-tungsten"
      >
        <circle cx="9" cy="9" r="5.5" />
        <path strokeLinecap="round" d="m13.5 13.5 3.5 3.5" />
      </svg>
      <input
        ref={inputRef}
        type="search"
        aria-label="Buscar películas por título"
        placeholder="Buscar por título"
        value={value}
        onChange={(event) => {
          const text = event.target.value;
          setDraft(text);
          window.clearTimeout(timer.current);
          timer.current = window.setTimeout(() => search(text), TYPING_DELAY_MS);
        }}
        className="w-full rounded-sm border border-edge bg-panel/90 py-1.5 pl-9 pr-9 text-sm transition-colors placeholder:text-fog hover:border-fog/70 focus:border-tungsten"
      />
      {value ? (
        <button
          type="button"
          aria-label="Limpiar búsqueda"
          onClick={clear}
          className="absolute right-2 top-1/2 flex h-5 w-5 -translate-y-1/2 items-center justify-center rounded-sm text-xs text-fog transition-colors hover:bg-edge hover:text-bone"
        >
          ✕
        </button>
      ) : (
        <kbd
          aria-hidden="true"
          className="pointer-events-none absolute right-2.5 top-1/2 hidden -translate-y-1/2 rounded-sm border border-edge bg-ink px-1.5 py-0.5 font-mono text-[10px] text-fog transition-opacity group-focus-within:opacity-0 sm:inline-flex"
        >
          /
        </kbd>
      )}
    </form>
  );
}
