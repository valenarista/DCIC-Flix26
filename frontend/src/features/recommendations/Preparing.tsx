import type { SystemStatus } from "../../api/types";

/** Aviso de una sección de recomendaciones todavía bloqueada, con el avance real. */
export function Preparing({ status }: { status: SystemStatus | null }) {
  const progress = status?.curation.progress ?? null;

  return (
    <div className="max-w-xl space-y-3 border-l-2 border-tungsten pl-4">
      <p>
        {status?.phase === "INDEXING"
          ? "Estamos entrenando el motor de recomendaciones."
          : "Las recomendaciones se habilitan cuando termina la curación del catálogo."}
      </p>
      {progress !== null && (
        <progress value={progress} max={1} aria-label="Avance de la curación" />
      )}
      <p className="text-sm text-fog">Esta sección se activa sola, no hace falta recargar.</p>
    </div>
  );
}
