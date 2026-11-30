import { pageWindow } from "../lib/pageWindow";

interface PaginationProps {
  page: number;
  totalPages: number;
  onChange: (page: number) => void;
}

const BUTTON = "min-w-9 rounded-sm px-2 py-1.5 text-sm transition-colors";
const STEP = `${BUTTON} text-bone hover:bg-edge disabled:text-fog/50 disabled:hover:bg-transparent`;

export function Pagination({ page, totalPages, onChange }: PaginationProps) {
  if (totalPages <= 1) return null;

  return (
    <nav aria-label="Paginación" className="mt-10 flex flex-wrap items-center justify-center gap-1">
      <button
        type="button"
        disabled={page <= 1}
        onClick={() => onChange(page - 1)}
        className={STEP}
      >
        Anterior
      </button>
      {pageWindow(page, totalPages).map((item, index) =>
        item === "gap" ? (
          <span key={`gap-${index}`} aria-hidden="true" className="px-1 text-fog">
            …
          </span>
        ) : (
          <button
            key={item}
            type="button"
            aria-label={`Página ${item}`}
            aria-current={item === page ? "page" : undefined}
            onClick={() => onChange(item)}
            className={`${BUTTON} ${item === page ? "bg-bone font-semibold text-ink" : "text-bone hover:bg-edge"}`}
          >
            {item}
          </button>
        ),
      )}
      <button
        type="button"
        disabled={page >= totalPages}
        onClick={() => onChange(page + 1)}
        className={STEP}
      >
        Siguiente
      </button>
    </nav>
  );
}
