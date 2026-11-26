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
      className="order-last w-full sm:order-none sm:w-auto sm:min-w-0 sm:max-w-md sm:flex-1"
    >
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
        className="w-full rounded-sm border border-edge bg-panel px-3 py-1.5 text-sm placeholder:text-fog"
      />
    </form>
  );
}
