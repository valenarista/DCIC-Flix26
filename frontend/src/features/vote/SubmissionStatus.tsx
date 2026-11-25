import { useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { useInteractionStatus } from "../../api/interactions";
import type { InteractionStatus } from "../../api/types";
import { Badge } from "../../components/Badge";
import { Stars } from "../../components/Stars";
import { rejectionMessage } from "../../lib/vote";

// Lo normal es que se publique en segundos; pasado esto se explica que sigue en la cola.
const SLOW_AFTER_MS = 15_000;

export interface Submission {
  interactionId: string;
  rating: number;
  text: string;
  sentAt: number;
}

interface SubmissionStatusProps {
  submission: Submission;
  movieId: string;
  userId: string;
}

/** El voto recién enviado: "pendiente" hasta que el worker lo guarda, después "publicada". */
export function SubmissionStatus({ submission, movieId, userId }: SubmissionStatusProps) {
  const queryClient = useQueryClient();
  const { data, dataUpdatedAt } = useInteractionStatus(submission.interactionId);
  const status = data?.status ?? "pending";

  useEffect(() => {
    if (status !== "persisted") return;
    for (const queryKey of [
      ["reviews", movieId],
      ["my-review", movieId, userId],
      ["recommendations", userId],
    ]) {
      void queryClient.invalidateQueries({ queryKey });
    }
  }, [status, movieId, userId, queryClient]);

  const slow = status === "pending" && dataUpdatedAt - submission.sentAt > SLOW_AFTER_MS;

  return (
    <div role="status" className="mt-5 max-w-prose border-l-2 border-tungsten pl-4">
      <div className="flex items-center gap-3">
        <StatusBadge status={status} />
        <Stars rating={submission.rating} />
      </div>
      <p className="mt-2 leading-relaxed">{submission.text}</p>
      {status === "rejected" && (
        <p className="mt-2 text-sm text-alert">{rejectionMessage(data?.reason ?? null)}</p>
      )}
      {data?.reason === "SUPERSEDED" && (
        <p className="mt-2 text-sm text-fog">Ya había un voto tuyo más nuevo: se conservó ese.</p>
      )}
      {slow && (
        <p className="mt-2 text-sm text-fog">
          Está en la cola y se publicará apenas se procese. No hace falta volver a enviarla.
        </p>
      )}
    </div>
  );
}

function StatusBadge({ status }: { status: InteractionStatus["status"] }) {
  if (status === "persisted") return <Badge tone="ok">Publicada</Badge>;
  if (status === "rejected") return <Badge tone="warn">Rechazada</Badge>;
  return <Badge tone="warn">Pendiente</Badge>;
}
