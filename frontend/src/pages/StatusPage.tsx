import { useSystemStatus } from "../hooks/useSystemStatus";

export function StatusPage() {
  const { status, failed } = useSystemStatus();

  return (
    <main className="mx-auto max-w-xl p-8">
      <h1 className="text-2xl font-semibold">DCIC-Flix26</h1>
      {status ? (
        <section className="mt-6 rounded-lg border border-slate-300 p-4">
          <p className="text-sm text-slate-500">Fase del sistema</p>
          <p className="text-3xl font-bold">{status.phase}</p>
          <p className="mt-2">{status.message}</p>
          {status.curation.progress !== null && (
            <progress className="mt-3 w-full" value={status.curation.progress} max={1} />
          )}
        </section>
      ) : (
        <p className="mt-6">
          {failed ? "No se pudo consultar el estado del sistema." : "Cargando…"}
        </p>
      )}
      {status && failed && (
        <p className="mt-3 text-sm text-amber-700">
          Sin conexión con el servidor: se muestra el último estado conocido.
        </p>
      )}
    </main>
  );
}
