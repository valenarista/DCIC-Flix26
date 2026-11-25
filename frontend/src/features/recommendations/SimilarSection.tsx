import { useSimilarMovies } from "../../api/catalog";
import { FeatureGate } from "../../components/FeatureGate";
import { MovieCarousel } from "../../components/MovieCarousel";
import { QueryError } from "../../components/QueryError";
import { CarouselSkeleton } from "./CarouselSkeleton";
import { Preparing } from "./Preparing";

export function SimilarSection({ movieId }: { movieId: string }) {
  return (
    <section aria-labelledby="similares" className="mt-14">
      <h2 id="similares" className="display text-4xl">
        Películas similares
      </h2>
      <div className="mt-5">
        <FeatureGate feature="recommendations" fallback={(status) => <Preparing status={status} />}>
          <Similar movieId={movieId} />
        </FeatureGate>
      </div>
    </section>
  );
}

function Similar({ movieId }: { movieId: string }) {
  const { data, error, isPending, refetch } = useSimilarMovies(movieId);

  if (isPending) return <CarouselSkeleton />;
  if (error) return <QueryError error={error} onRetry={() => void refetch()} />;
  if (data.items.length === 0) {
    return <p className="text-fog">Todavía no encontramos películas parecidas.</p>;
  }

  return (
    <>
      {data.fallback && (
        <p className="mb-4 max-w-prose text-sm text-fog">
          El recomendador no está disponible: te mostramos populares de los mismos géneros.
        </p>
      )}
      <MovieCarousel
        label="Películas similares"
        items={data.items.map((item) => ({ movie: item.movie, caption: item.explanation }))}
      />
    </>
  );
}
