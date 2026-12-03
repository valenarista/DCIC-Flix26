import type { Phase, SystemStatus } from "../api/types";
import { useSystemStatus } from "../state/status";
import { Badge } from "./Badge";

const LABELS: Record<Exclude<Phase, "READY">, string> = {
  CURATING: "Curando",
  INDEXING: "Entrenando",
  DEGRADED: "Degradado",
};

const HINTS: Record<Exclude<Phase, "READY">, string> = {
  CURATING:
    "Podés explorar el catálogo y leer las reseñas. Las recomendaciones y los votos se habilitan al terminar.",
  INDEXING: "El catálogo ya está limpio. Falta preparar las recomendaciones.",
  DEGRADED: "Tus votos se guardan igual y se suman al modelo cuando el recomendador vuelva.",
};

const STRIP = "border-b border-edge/80 bg-panel/90 backdrop-blur-sm";
const INNER = "mx-auto w-full max-w-7xl px-4 py-3 sm:px-6";

/** Avisa del estado transitorio del arranque en frío; con todo listo desaparece. */
export function StatusBanner() {
  const { status, unreachable, unlockedAt } = useSystemStatus();

  return (
    // Región viva: los lectores de pantalla anuncian los cambios de fase sin recargar.
    <div role="status" aria-live="polite">
      {unreachable && (
        <div className={STRIP}>
          <p className={`${INNER} text-sm text-fog`}>
            {status === null
              ? "No pudimos consultar el estado del sistema. Seguimos intentando."
              : "Perdimos la conexión con el servidor. Mostramos lo último que sabemos y seguimos intentando."}
          </p>
        </div>
      )}
      {status?.phase === "READY"
        ? unlockedAt !== null && (
            <div key={unlockedAt} className={`${STRIP} retires overflow-hidden`}>
              <p className={`${INNER} flex items-center gap-3 text-sm`}>
                <Badge tone="ok">Listo</Badge>
                Ya podés ver recomendaciones y votar.
              </p>
            </div>
          )
        : status && <Transitional status={status} phase={status.phase} />}
    </div>
  );
}

function Transitional({ status, phase }: { status: SystemStatus; phase: Exclude<Phase, "READY"> }) {
  const progress = status.curation.progress;
  const failed = phase === "CURATING" && status.curation.status === "failed";
  const loadingModel = phase === "INDEXING" && status.recommender.status === "ready";
  const label = failed ? "Reanudando" : loadingModel ? "Cargando" : LABELS[phase];

  return (
    <div className={STRIP}>
      <div className={`${INNER} space-y-2`}>
        <p className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
          <Badge tone="warn">
            <span className="inline-flex items-center gap-1.5">
              <span
                aria-hidden="true"
                className={`h-1.5 w-1.5 rounded-full bg-tungsten ${failed ? "" : "animate-pulse motion-reduce:animate-none"}`}
              />
              {label}
            </span>
          </Badge>
          <span>{status.message}</span>
        </p>
        {phase === "CURATING" && progress !== null && (
          <div className={failed ? undefined : "progress-live"}>
            <progress value={progress} max={1} aria-label="Avance de la curación" />
          </div>
        )}
        <p className="text-sm text-fog">{HINTS[phase]}</p>
      </div>
    </div>
  );
}
