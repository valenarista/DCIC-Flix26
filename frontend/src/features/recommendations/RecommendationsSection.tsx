import { useRecommendations } from "../../api/catalog";
import { FeaturedMovie } from "../../components/FeaturedMovie";
import { FeatureGate } from "../../components/FeatureGate";
import { MovieCarousel } from "../../components/MovieCarousel";
import { QueryError } from "../../components/QueryError";
import { useActiveUser } from "../../state/user";
import { CarouselSkeleton } from "./CarouselSkeleton";
import { Preparing } from "./Preparing";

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

function Recommendations({ userId, userName }: { userId: string; userName: string }) {
  const { data, error, isPending, refetch } = useRecommendations(userId);

  if (isPending) return <CarouselSkeleton />;
  if (error) return <QueryError error={error} onRetry={() => void refetch()} />;

  const [featured, ...rest] = data.items;

  return (
    <div className="space-y-6">
      {data.fallback && (
        <p className="max-w-prose text-sm text-fog">
          {data.model_version === null
            ? "El recomendador no está disponible: te mostramos las más populares."
            : `Todavía no tenemos historial de ${userName}: te mostramos las más populares.`}
        </p>
      )}
      {featured && (
        <FeaturedMovie
          movie={featured.movie}
          eyebrow={data.fallback ? "Popular en el catálogo" : `Destacada para ${userName}`}
          caption={featured.explanation}
        />
      )}
      {rest.length > 0 && (
        <MovieCarousel
          label={`Recomendadas para ${userName}`}
          items={rest.map((item) => ({ movie: item.movie, caption: item.explanation }))}
        />
      )}
    </div>
  );
}
