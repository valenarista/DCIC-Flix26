import type { SystemStatus } from "../../api/types";
import { STEP_LABELS } from "../../lib/audit";

const STEPS = Object.keys(STEP_LABELS);

/** Progreso en vivo de la curación, con el mismo estado que el banner (llega por SSE). */
export function CurationProgress({
  curation,
  showsPrevious,
}: {
  curation: SystemStatus["curation"];
  /** Si abajo se muestra la corrida publicada antes de esta. */
  showsPrevious: boolean;
}) {
  const current = curation.step === null ? -1 : STEPS.indexOf(curation.step);
  const failed = curation.status === "failed";

  return (
    <section aria-labelledby="curacion" className="mt-8 rounded-sm bg-panel p-5 ring-1 ring-edge">
      <h2 id="curacion" className="text-lg font-semibold">
        {failed ? "Curación interrumpida" : "Curación en curso"}
      </h2>
      {failed && (
        <p className="mt-1 text-sm text-fog">
          Se reanuda sola en unos segundos desde la caché del LLM.
        </p>
      )}
      <ol className="mt-4 grid gap-2 sm:grid-cols-3 lg:grid-cols-6">
        {STEPS.map((step, index) => {
          const state = index < current ? "done" : index === current ? "current" : "pending";
          return (
            <li
              key={step}
              aria-current={state === "current" ? "step" : undefined}
              className={`border-t-2 pt-2 text-sm ${
                state === "done"
                  ? "border-signal text-bone"
                  : state === "current"
                    ? "border-tungsten font-semibold text-bone"
                    : "border-edge text-fog"
              }`}
            >
              {STEP_LABELS[step]}
              {state === "done" && <span className="sr-only"> (terminado)</span>}
            </li>
          );
        })}
      </ol>
      {curation.step === "imputation" && curation.progress !== null && (
        <div className="mt-4">
          <p className="mb-1 text-sm text-fog">
            Textos inferidos: {Math.round(curation.progress * 100)} %
          </p>
          <progress value={curation.progress} max={1} aria-label="Avance de la imputación" />
        </div>
      )}
      {showsPrevious && (
        <p className="mt-4 text-sm text-fog">
          Lo que sigue es la auditoría de la última corrida publicada; esta se muestra al terminar.
        </p>
      )}
    </section>
  );
}
