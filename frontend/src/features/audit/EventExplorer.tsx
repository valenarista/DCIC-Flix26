import { useEffect, useState } from "react";
import { Link } from "react-router";
import { AUDIT_PAGE_SIZE, useAuditEvents } from "../../api/audit";
import type { AuditAction, AuditEvent } from "../../api/types";
import { Badge } from "../../components/Badge";
import { Pagination } from "../../components/Pagination";
import { QueryError } from "../../components/QueryError";
import { Skeleton } from "../../components/Skeleton";
import { useDebouncedValue } from "../../hooks/useDebouncedValue";
import { ACTION_LABELS, ENTITY_LABELS, type RuleRow } from "../../lib/audit";
import { EXPLORER_ID, useExplorerQuery } from "./explorerQuery";

const SELECT = "max-w-full rounded-sm border border-edge bg-panel px-3 py-2 text-sm";
const ID_PATTERN = /^[0-9a-f]{0,24}$/;

/** Eventos de la corrida publicada, filtrables por regla, entidad, acción o id. */
export function EventExplorer({ rows }: { rows: RuleRow[] }) {
  const { query, update } = useExplorerQuery();
  const [id, setId] = useState(query.q);
  const [urlId, setUrlId] = useState(query.q);
  // Si el filtro cambia desde afuera (una tarjeta de regla lo limpia), el campo lo sigue.
  if (query.q !== urlId) {
    setUrlId(query.q);
    setId(query.q);
  }
  const debouncedId = useDebouncedValue(id, 300);
  const idValid = ID_PATTERN.test(id);
  const { data, error, isPending, isPlaceholderData, refetch } = useAuditEvents(query, true);
  const [open, setOpen] = useState<number | null>(null);

  useEffect(() => {
    if (ID_PATTERN.test(debouncedId) && debouncedId !== query.q) update({ q: debouncedId });
    // Solo reacciona al texto ya estabilizado; `update` cambia con cada render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [debouncedId]);

  const goTo = (page: number) => {
    update({ page });
    setOpen(null);
    document.getElementById(EXPLORER_ID)?.scrollIntoView();
  };

  return (
    <section aria-labelledby={EXPLORER_ID} className="mt-14">
      <h2 id={EXPLORER_ID} tabIndex={-1} className="display scroll-mt-24 text-4xl">
        Explorador
      </h2>
      <div className="mt-4 flex flex-wrap gap-3">
        <select
          aria-label="Regla"
          value={query.rule}
          onChange={(event) => update({ rule: event.target.value })}
          className={SELECT}
        >
          <option value="">Todas las reglas</option>
          {rows.map((row) => (
            <option key={row.rule} value={row.rule}>
              {row.rule} · {row.label}
            </option>
          ))}
        </select>
        <select
          aria-label="Entidad"
          value={query.entity}
          onChange={(event) => update({ entity: event.target.value })}
          className={SELECT}
        >
          <option value="">Películas y reseñas</option>
          {Object.entries(ENTITY_LABELS).map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
        <select
          aria-label="Acción"
          value={query.action}
          onChange={(event) => update({ action: event.target.value })}
          className={SELECT}
        >
          <option value="">Todas las acciones</option>
          {Object.entries(ACTION_LABELS).map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
        <label className="flex flex-col">
          <span className="sr-only">Id de película o reseña</span>
          <input
            type="search"
            value={id}
            onChange={(event) => setId(event.target.value.trim().toLowerCase())}
            placeholder="Id (o su comienzo)"
            aria-invalid={!idValid}
            aria-describedby={idValid ? undefined : "id-error"}
            className={`${SELECT} w-64 font-mono placeholder:font-sans`}
          />
          {!idValid && (
            <span id="id-error" className="mt-1 text-xs text-alert">
              Solo dígitos hexadecimales, hasta 24.
            </span>
          )}
        </label>
      </div>

      {data && (
        <p className="mt-4 text-sm text-fog">
          {data.total.toLocaleString("es-AR")} {data.total === 1 ? "evento" : "eventos"}
        </p>
      )}

      <div className="mt-3">
        {error ? (
          <QueryError error={error} onRetry={() => void refetch()} />
        ) : isPending ? (
          <div className="space-y-2" aria-busy="true">
            {Array.from({ length: 5 }, (_, index) => (
              <Skeleton key={index} className="h-11" />
            ))}
          </div>
        ) : data.items.length === 0 ? (
          <p className="text-fog">Ningún evento coincide con los filtros.</p>
        ) : (
          <ul
            className={`divide-y divide-edge rounded-sm ring-1 ring-edge ${isPlaceholderData ? "opacity-60" : ""}`}
          >
            {data.items.map((event, index) => (
              <EventRow
                key={`${data.page}-${index}`}
                event={event}
                open={open === index}
                onToggle={() => setOpen(open === index ? null : index)}
              />
            ))}
          </ul>
        )}
      </div>

      <Pagination
        page={query.page}
        totalPages={Math.ceil((data?.total ?? 0) / AUDIT_PAGE_SIZE)}
        onChange={goTo}
      />
    </section>
  );
}

const ACTION_TONES: Partial<Record<AuditAction, "ok" | "warn">> = {
  flagged: "warn",
  imputed: "ok",
};

function EventRow({
  event,
  open,
  onToggle,
}: {
  event: AuditEvent;
  open: boolean;
  onToggle: () => void;
}) {
  const detailId = `evento-${event.entity_id}-${event.rule}`;

  return (
    <li>
      <button
        type="button"
        aria-expanded={open}
        aria-controls={detailId}
        onClick={onToggle}
        className="flex w-full flex-wrap items-center gap-x-4 gap-y-1 px-4 py-3 text-left text-sm hover:bg-panel"
      >
        <span className="w-12 font-mono font-semibold">{event.rule}</span>
        <span className="w-16 text-fog">{ENTITY_LABELS[event.entity]}</span>
        <span className="font-mono text-xs break-all">{event.entity_id}</span>
        <span className="ml-auto">
          <Badge tone={ACTION_TONES[event.action]}>{ACTION_LABELS[event.action]}</Badge>
        </span>
        <span aria-hidden="true" className="text-fog">
          {open ? "▴" : "▾"}
        </span>
      </button>
      {open && <EventDetail id={detailId} event={event} />}
    </li>
  );
}

function EventDetail({ id, event }: { id: string; event: AuditEvent }) {
  const fields = [...new Set([...Object.keys(event.before), ...Object.keys(event.after)])];
  const evidence = event.evidence ?? {};
  const rationale = typeof evidence.rationale === "string" ? evidence.rationale : null;
  const others = Object.entries(evidence).filter(
    ([key, value]) => key !== "rationale" && value !== null,
  );

  return (
    <div id={id} className="space-y-4 bg-panel px-4 pt-2 pb-5 text-sm">
      {fields.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full table-fixed">
            <thead>
              <tr className="text-left text-xs text-fog">
                <th className="w-32 py-1 pr-4 font-normal">Campo</th>
                <th className="py-1 pr-4 font-normal">Antes</th>
                <th className="py-1 font-normal">Después</th>
              </tr>
            </thead>
            <tbody className="align-top">
              {fields.map((field) => {
                // Un campo que solo está en `before` es contexto (el texto que leyó el LLM,
                // por ejemplo), no algo que la regla haya cambiado.
                const changed = field in event.after;
                return (
                  <tr key={field}>
                    <th scope="row" className="py-1 pr-4 text-left font-mono font-normal text-fog">
                      {field}
                    </th>
                    <td className="py-1 pr-4">
                      <Value
                        text={show(event.before, field)}
                        className={changed ? "bg-alert/15" : ""}
                      />
                    </td>
                    <td className="py-1">
                      {changed ? (
                        <Value text={show(event.after, field)} className="bg-signal/15" />
                      ) : (
                        <span className="text-xs text-fog">Sin cambios</span>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      {rationale && (
        <blockquote className="border-l-2 border-tungsten pl-3">
          <p className="text-xs text-fog">Justificación del LLM</p>
          <p className="mt-0.5">{rationale}</p>
        </blockquote>
      )}
      {others.length > 0 && (
        <dl className="grid gap-x-6 gap-y-1 sm:grid-cols-[auto_1fr]">
          {others.map(([key, value]) => (
            <div key={key} className="contents">
              <dt className="font-mono text-fog">{key}</dt>
              <dd className="font-mono text-xs break-all">{format(value)}</dd>
            </div>
          ))}
        </dl>
      )}
      {event.entity === "movie" && event.action !== "deleted" && (
        <Link
          to={`/movies/${event.entity_id}`}
          className="inline-block font-semibold underline underline-offset-2 hover:text-tungsten"
        >
          Ver la película
        </Link>
      )}
    </div>
  );
}

function Value({ text, className }: { text: string; className: string }) {
  return (
    <span
      className={`rounded-sm px-1 font-mono text-xs break-all whitespace-pre-wrap ${className}`}
    >
      {text}
    </span>
  );
}

function show(document: Record<string, unknown>, field: string): string {
  return field in document ? format(document[field]) : "—";
}

function format(value: unknown): string {
  return typeof value === "string" ? value : JSON.stringify(value);
}
