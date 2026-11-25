import { useRecommendations } from "../../api/catalog";
import type { SystemStatus } from "../../api/types";
import { FeatureGate } from "../../components/FeatureGate";
import { MovieCarousel } from "../../components/MovieCarousel";
import { QueryError } from "../../components/QueryError";
import { Skeleton } from "../../components/Skeleton";
import { useActiveUser } from "../../state/user";

/** "Recomendadas para vos": bloqueada hasta que el motor está entrenado (PLAN.md §4.3). */
export function RecommendationsSection() {
  const { user } = useActiveUser();

  return (
    <section aria-labelledby="recomendadas" className="mb-14">
      <h2 id="recomendadas" className="display text-4xl sm:text-5xl">
        Recomendadas para vos
      </h2>
      <div className="mt-5">
        <FeatureGate feature="recommendations" fallback={(status) => <Preparing status={status} />}>
          {user ? (
            <Recommendations userId={user.user_id} userName={user.user_name} />
          ) : (
            <p className="max-w-prose text-fog">
              Elegí un usuario en la esquina superior para ver qué le recomendamos según lo que ya
              votó.
            </p>
          )}
        </FeatureGate>
      </div>
    </section>
  );
}

function Preparing({ status }: { status: SystemStatus | null }) {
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

function Recommendations({ userId, userName }: { userId: string; userName: string }) {
  const { data, error, isPending, refetch } = useRecommendations(userId);

  if (isPending) {
    return (
      <div className="flex gap-4 overflow-hidden" aria-busy="true">
        {Array.from({ length: 6 }, (_, index) => (
          <Skeleton key={index} className="aspect-[2/3] w-44 shrink-0" />
        ))}
      </div>
    );
  }
  if (error) return <QueryError error={error} onRetry={() => void refetch()} />;

  return (
    <>
      {data.fallback && (
        <p className="mb-4 max-w-prose text-sm text-fog">
          Todavía no tenemos historial de {userName}: te mostramos las más populares.
        </p>
      )}
      <MovieCarousel
        label={`Recomendadas para ${userName}`}
        items={data.items.map((item) => ({ movie: item.movie, caption: item.explanation }))}
      />
    </>
  );
}
