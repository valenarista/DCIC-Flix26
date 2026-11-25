import { useState } from "react";
import { useMyReview, useSubmitVote } from "../../api/interactions";
import { FeatureGate } from "../../components/FeatureGate";
import { QueryError } from "../../components/QueryError";
import { Skeleton } from "../../components/Skeleton";
import { useActiveUser, type ActiveUser } from "../../state/user";
import { SubmissionStatus, type Submission } from "./SubmissionStatus";
import { VoteForm } from "./VoteForm";

export function VoteSection({ movieId }: { movieId: string }) {
  const { user } = useActiveUser();

  return (
    <section aria-labelledby="tu-resena" className="mt-14">
      <h2 id="tu-resena" className="display text-4xl">
        Tu reseña
      </h2>
      <FeatureGate
        feature="interactions"
        fallback={() => (
          <p className="mt-5 max-w-prose border-l-2 border-tungsten pl-4">
            Los votos se habilitan cuando termina de prepararse el catálogo. Esta sección se activa
            sola.
          </p>
        )}
      >
        {user ? (
          // La clave descarta el envío anterior al cambiar de película o de usuario.
          <Vote key={`${movieId}:${user.user_id}`} movieId={movieId} user={user} />
        ) : (
          <p className="mt-5 text-fog">Elegí un usuario arriba para puntuar esta película.</p>
        )}
      </FeatureGate>
    </section>
  );
}

function Vote({ movieId, user }: { movieId: string; user: ActiveUser }) {
  const mine = useMyReview(movieId, user.user_id);
  const submit = useSubmitVote();
  const [submission, setSubmission] = useState<Submission | null>(null);

  if (mine.isPending) return <Skeleton className="mt-5 h-48 max-w-prose" />;
  if (mine.error) return <QueryError error={mine.error} onRetry={() => void mine.refetch()} />;

  const send = (rating: number, text: string) => {
    submit.mutate(
      { user_id: user.user_id, movie_id: movieId, rating, text },
      {
        onSuccess: ({ interaction_id }) =>
          setSubmission({ interactionId: interaction_id, rating, text, sentAt: Date.now() }),
      },
    );
  };

  return (
    <>
      {submission && (
        <SubmissionStatus
          key={submission.interactionId}
          submission={submission}
          movieId={movieId}
          userId={user.user_id}
        />
      )}
      {/* Cuando la reseña guardada cambia, el formulario vuelve a precargarse con ella. */}
      <VoteForm
        key={`${mine.data?.id ?? "new"}:${mine.data?.date ?? ""}`}
        existing={mine.data}
        sending={submit.isPending}
        error={submit.error}
        onSubmit={send}
      />
    </>
  );
}
