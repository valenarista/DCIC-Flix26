import type { ReactNode } from "react";
import type { AuditRun } from "../../api/types";
import { Badge } from "../../components/Badge";
import { formatSeconds, runSeconds, STEP_LABELS } from "../../lib/audit";

const DATE_TIME = new Intl.DateTimeFormat("es-AR", { dateStyle: "long", timeStyle: "short" });

/** Encabezado de la corrida y postcondiciones: el "después" que exige la validación final. */
export function RunOverview({ run }: { run: AuditRun }) {
  const seconds = runSeconds(run);
  const model = run.imputation ?? run.calibration;

  return (
    <section aria-label="Corrida" className="mt-8 space-y-6">
      <dl className="grid gap-x-8 gap-y-4 sm:grid-cols-2 lg:grid-cols-4">
        <Field label="Corrida">
          <span className="font-mono">{run.run_id}</span>
        </Field>
        <Field label="Inicio">{DATE_TIME.format(new Date(run.started_at))}</Field>
        <Field label="Duración">{seconds === null ? "—" : formatSeconds(seconds)}</Field>
        <Field label="Versión de reglas">{run.rules_version}</Field>
        <Field label="Modelo del LLM">
          {model ? (
            <>
              <span className="font-mono">{model.model}</span>
              <span className="text-fog"> · prompt v{model.prompt_version}</span>
            </>
          ) : (
            "Sin imputación"
          )}
        </Field>
      </dl>

      {Object.keys(run.durations).length > 0 && (
        <div>
          <h2 className="text-sm text-fog">Tiempo por paso</h2>
          <ul className="mt-2 flex flex-wrap gap-x-6 gap-y-1 text-sm">
            {Object.entries(run.durations).map(([step, value]) => (
              <li key={step}>
                {STEP_LABELS[step] ?? step} <span className="text-fog">{formatSeconds(value)}</span>
              </li>
            ))}
          </ul>
        </div>
      )}

      {run.postconditions && <Postconditions run={run} />}
    </section>
  );
}

function Postconditions({ run }: { run: AuditRun }) {
  const post = run.postconditions!;
  const checks = [
    { label: "Reseñas huérfanas", value: post.orphan_reviews },
    { label: "Votos duplicados", value: post.duplicate_votes },
    { label: "Sin clasificar", value: post.unclassified },
  ];

  return (
    <div>
      <h2 className="text-sm text-fog">Catálogo publicado</h2>
      <ul className="mt-2 grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
        <Tile label="Películas" value={post.movies} />
        <Tile label="Reseñas" value={post.reviews} />
        {checks.map((check) => (
          <Tile key={check.label} label={check.label} value={check.value}>
            {check.value === 0 ? (
              <Badge tone="ok">✓ Cumple</Badge>
            ) : (
              <Badge tone="warn">Revisar</Badge>
            )}
          </Tile>
        ))}
      </ul>
    </div>
  );
}

function Tile({ label, value, children }: { label: string; value: number; children?: ReactNode }) {
  return (
    <li className="rounded-sm bg-panel p-4 ring-1 ring-edge">
      <p className="text-sm text-fog">{label}</p>
      <p className="mt-1 flex items-center gap-3 text-2xl font-semibold tabular-nums">
        {value.toLocaleString("es-AR")}
        {children}
      </p>
    </li>
  );
}

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <dt className="text-sm text-fog">{label}</dt>
      <dd className="mt-0.5">{children}</dd>
    </div>
  );
}
