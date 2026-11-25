import { ApiError } from "../api/http";

export function QueryError({ error, onRetry }: { error: unknown; onRetry: () => void }) {
  const message =
    error instanceof ApiError ? error.message : "No pudimos conectar con el servidor.";

  return (
    <div role="alert" className="rounded-sm border border-alert/40 bg-alert/10 p-4 text-sm">
      <p>{message}</p>
      <button
        type="button"
        onClick={onRetry}
        className="mt-2 font-semibold underline underline-offset-2 hover:text-tungsten"
      >
        Volver a intentar
      </button>
    </div>
  );
}
