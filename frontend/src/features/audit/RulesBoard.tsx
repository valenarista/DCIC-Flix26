import { ACTION_LABELS, ENTITY_LABELS, type RuleRow } from "../../lib/audit";

/** Una tarjeta por regla y el gráfico antes contra después (PLAN.md §6.4). */
export function RulesBoard({
  rows,
  onSelect,
}: {
  rows: RuleRow[];
  onSelect: (rule: string) => void;
}) {
  return (
    <section aria-labelledby="reglas" className="mt-14">
      <h2 id="reglas" className="display text-4xl">
        Reglas
      </h2>
      <p className="mt-1 max-w-prose text-sm text-fog">
        Detectadas en el crudo, corregidas por cada regla y marcadas sin corregir. Tocá una tarjeta
        para ver sus eventos.
      </p>
      <ul className="mt-5 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {rows.map((row) => (
          <li key={row.rule}>
            <RuleCard row={row} onSelect={onSelect} />
          </li>
        ))}
      </ul>
      <BeforeAfterChart rows={rows} />
    </section>
  );
}

function RuleCard({ row, onSelect }: { row: RuleRow; onSelect: (rule: string) => void }) {
  return (
    <button
      type="button"
      onClick={() => onSelect(row.rule)}
      className="h-full w-full rounded-sm bg-panel p-4 text-left ring-1 ring-edge hover:ring-tungsten"
    >
      <span className="flex items-baseline gap-2">
        <span className="font-mono font-semibold">{row.rule}</span>
        {row.entity && <span className="text-xs text-fog">{ENTITY_LABELS[row.entity]}</span>}
      </span>
      <span className="mt-1 block text-sm">{row.label}</span>
      <span className="mt-3 grid grid-cols-3 gap-2 text-sm">
        <Count label="Detectadas" value={row.before} />
        <Count label="Corregidas" value={row.fixed} />
        <Count label="Marcadas" value={row.flagged} />
      </span>
      {row.rule === "L01" && (
        <span className="mt-2 block text-xs text-fog">
          Además de los nulos del crudo, recibe los ratings inválidos que R06 deja vacíos.
        </span>
      )}
      {row.removedEarlier > 0 && (
        <span className="mt-2 block text-xs text-fog">
          {row.removedEarlier === 1
            ? "1 ya la había eliminado otra regla antes de llegar a esta."
            : `${row.removedEarlier.toLocaleString("es-AR")} ya las había eliminado otra regla antes de llegar a esta.`}
        </span>
      )}
      {row.actions.length > 1 && (
        <span className="mt-2 block text-xs text-fog">
          {row.actions
            .map(([action, n]) => `${ACTION_LABELS[action]}: ${n.toLocaleString("es-AR")}`)
            .join(" · ")}
        </span>
      )}
    </button>
  );
}

function Count({ label, value }: { label: string; value: number }) {
  return (
    <span>
      <span className="block text-xs text-fog">{label}</span>
      <span className="font-semibold tabular-nums">{value.toLocaleString("es-AR")}</span>
    </span>
  );
}

/** Barras horizontales pareadas con escala común. Los números van como texto al costado,
 * así el gráfico también se lee como tabla y la serie no depende solo del color. */
function BeforeAfterChart({ rows }: { rows: RuleRow[] }) {
  const max = Math.max(1, ...rows.map((row) => Math.max(row.before, row.after)));
  const width = (value: number) => `${(value / max) * 100}%`;

  return (
    <figure className="mt-10 rounded-sm bg-panel p-5 ring-1 ring-edge">
      <figcaption className="flex flex-wrap items-center justify-between gap-3">
        <span className="font-semibold">Antes y después, por regla</span>
        <span className="flex gap-4 text-sm text-fog">
          <Legend color="bg-series-1" label="Antes: detectadas en el crudo" />
          <Legend color="bg-series-2" label="Después: en el catálogo limpio" />
        </span>
      </figcaption>
      <table className="mt-4 w-full text-sm">
        <thead className="sr-only">
          <tr>
            <th>Regla</th>
            <th>Barras</th>
            <th>Antes</th>
            <th>Después</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr
              key={row.rule}
              title={`${row.rule}: ${row.before.toLocaleString("es-AR")} antes, ${row.after.toLocaleString("es-AR")} después`}
              className="hover:bg-edge/40"
            >
              <th scope="row" className="w-14 py-1 pr-3 text-left font-mono font-normal">
                {row.rule}
              </th>
              <td className="py-1" aria-hidden="true">
                <div className="space-y-0.5">
                  <div className="h-2 rounded-r bg-series-1" style={{ width: width(row.before) }} />
                  <div
                    className="h-2 rounded-r bg-series-2"
                    style={{ width: row.after ? width(row.after) : 0 }}
                  />
                </div>
              </td>
              <td className="w-16 py-1 pl-3 text-right tabular-nums">
                {row.before.toLocaleString("es-AR")}
              </td>
              <td className="w-16 py-1 pl-2 text-right tabular-nums text-fog">
                → {row.after.toLocaleString("es-AR")}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="mt-3 text-xs text-fog">
        Solo las reglas que marcan sin corregir pueden quedar por encima de cero después.
      </p>
    </figure>
  );
}

function Legend({ color, label }: { color: string; label: string }) {
  return (
    <span className="flex items-center gap-1.5">
      <span aria-hidden="true" className={`size-2.5 rounded-sm ${color}`} />
      {label}
    </span>
  );
}
