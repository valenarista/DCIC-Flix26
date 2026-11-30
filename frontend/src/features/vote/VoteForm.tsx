import { useId, useState, type FormEvent } from "react";
import { ApiError } from "../../api/http";
import type { Review } from "../../api/types";
import { TEXT_MAX, voteProblem } from "../../lib/vote";
import { StarInput } from "./StarInput";

interface VoteFormProps {
  existing: Review | null;
  sending: boolean;
  error: unknown;
  onSubmit: (rating: number, text: string) => void;
}

/** Puntaje y comentario en una sola acción. Con una reseña previa, arranca precargado. */
export function VoteForm({ existing, sending, error, onSubmit }: VoteFormProps) {
  const [rating, setRating] = useState(existing?.rating ?? null);
  const [text, setText] = useState(existing?.text ?? "");
  const [attempted, setAttempted] = useState(false);
  const textId = useId();
  const problem = voteProblem(rating, text);

  const submit = (event: FormEvent) => {
    event.preventDefault();
    setAttempted(true);
    if (problem === null && rating !== null) onSubmit(rating, text.trim());
  };

  return (
    <form onSubmit={submit} noValidate className="mt-5 max-w-prose space-y-4">
      {existing && (
        <p className="text-sm text-fog">
          Ya reseñaste esta película: al enviar, reemplazás tu reseña anterior.
        </p>
      )}
      <StarInput value={rating} onChange={setRating} />
      <div>
        <label htmlFor={textId} className="text-sm text-fog">
          Tu reseña
        </label>
        <textarea
          id={textId}
          rows={4}
          value={text}
          onChange={(event) => setText(event.target.value)}
          placeholder="¿Qué te pareció?"
          className="mt-1 w-full rounded-sm border border-edge bg-panel px-3 py-2 transition-colors placeholder:text-fog focus:border-tungsten"
        />
        <p className="text-right text-xs text-fog">
          {text.trim().length} / {TEXT_MAX}
        </p>
      </div>
      {attempted && problem && (
        <p role="alert" className="text-sm text-alert">
          {problem}
        </p>
      )}
      {!!error && (
        <p role="alert" className="text-sm text-alert">
          {error instanceof ApiError ? error.message : "No pudimos conectar con el servidor."}
        </p>
      )}
      <button
        type="submit"
        disabled={sending}
        className="rounded-sm bg-bone px-4 py-2 font-semibold text-ink transition-colors hover:bg-tungsten disabled:opacity-60"
      >
        {sending ? "Enviando…" : existing ? "Actualizar mi reseña" : "Publicar mi reseña"}
      </button>
    </form>
  );
}
