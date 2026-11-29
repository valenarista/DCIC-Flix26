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

  if (draft !== null && draft === urlQuery) setDraft(null);

  useEffect(() => () => window.clearTimeout(timer.current), []);

  const search = (q: string) => {
    window.clearTimeout(timer.current);
    navigate(homeUrl(q.trim()), { replace: true });
  };

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    search(draft ?? urlQuery);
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
        type="search"
        aria-label="Buscar películas por título"
        placeholder="Buscar por título"
        value={draft ?? urlQuery}
        onChange={(event) => {
          const text = event.target.value;
          setDraft(text);
          window.clearTimeout(timer.current);
          timer.current = window.setTimeout(() => search(text), TYPING_DELAY_MS);
        }}
        className="w-full rounded-sm border border-edge bg-panel/90 py-1.5 pl-9 pr-3 text-sm transition-colors placeholder:text-fog hover:border-fog/70 focus:border-tungsten"
      />
    </form>
  );
}
