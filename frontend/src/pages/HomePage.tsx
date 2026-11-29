import { useSearchParams } from "react-router";
import { PAGE_SIZE, useGenres, useMovies, type MovieQuery, type MovieSort } from "../api/catalog";
import { MovieCard } from "../components/MovieCard";
import { Pagination } from "../components/Pagination";
import { QueryError } from "../components/QueryError";
import { Skeleton } from "../components/Skeleton";
import { RecommendationsSection } from "../features/recommendations/RecommendationsSection";

const SORTS: Record<MovieSort, string> = {
  title: "Título, de la A a la Z",
  year: "Más recientes primero",
  rating: "Mejor puntuadas primero",
};

const GRID =
  "grid grid-cols-2 gap-x-4 gap-y-8 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5 xl:grid-cols-6";
const SELECT =
  "rounded-sm border border-edge bg-panel/90 px-3 py-2 text-sm transition-colors hover:border-fog focus:border-tungsten";

function readQuery(params: URLSearchParams): MovieQuery {
  const sort = params.get("sort");
  return {
    q: params.get("q") ?? "",
    genre: params.get("genre") ?? "",
    sort: sort === "year" || sort === "rating" ? sort : "title",
    page: Math.max(1, Number(params.get("page")) || 1),
  };
}

export function HomePage() {
  const [params, setParams] = useSearchParams();
  const query = readQuery(params);
  const movies = useMovies(query);
  const genres = useGenres();

  // Los filtros viven en la URL: se pueden compartir y el botón Atrás los respeta.
  const update = (changes: Partial<MovieQuery>) => {
    const next = new URLSearchParams(params);
    if (!("page" in changes)) next.delete("page");
    for (const [key, value] of Object.entries(changes)) {
      if (value === "" || value === undefined || (key === "sort" && value === "title")) {
        next.delete(key);
      } else {
        next.set(key, String(value));
      }
    }
    setParams(next);
  };

  const total = movies.data?.total ?? 0;
  const totalPages = Math.ceil(total / PAGE_SIZE);
  const filtered = query.q !== "" || query.genre !== "";

  return (
    <>
      {/* Con una búsqueda activa los resultados son lo importante: van arriba. */}
      {!filtered && <RecommendationsSection />}

      <section aria-labelledby="catalogo">
        <h2 id="catalogo" className="display text-4xl sm:text-5xl">
          {query.q ? `Resultados para “${query.q}”` : "Catálogo"}
        </h2>

        <div className="mt-5 flex flex-wrap items-end gap-4">
          <label className="grid gap-1 text-sm text-fog">
            Género
            <select
              value={query.genre}
              onChange={(event) => update({ genre: event.target.value })}
              className={SELECT}
            >
              <option value="">Todos los géneros</option>
              {genres.data?.map((genre) => (
                <option key={genre} value={genre}>
                  {genre}
                </option>
              ))}
            </select>
          </label>
          <label className="grid gap-1 text-sm text-fog">
            Ordenar por
            <select
              value={query.sort}
              onChange={(event) => update({ sort: event.target.value as MovieSort })}
              className={SELECT}
            >
              {Object.entries(SORTS).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          {filtered && (
            <button
              type="button"
              onClick={() => update({ q: "", genre: "" })}
              className="py-2 text-sm text-fog underline underline-offset-2 hover:text-bone"
            >
              Quitar filtros
            </button>
          )}
          <p aria-live="polite" className="ml-auto py-2 text-sm text-fog">
            {movies.data && `${total.toLocaleString("es-AR")} películas`}
          </p>
        </div>

        <div className="mt-6">
          {movies.error ? (
            <QueryError error={movies.error} onRetry={() => void movies.refetch()} />
          ) : movies.isPending ? (
            <div className={GRID} aria-busy="true">
              {Array.from({ length: PAGE_SIZE }, (_, index) => (
                <Skeleton key={index} className="aspect-[2/3]" />
              ))}
            </div>
          ) : movies.data.items.length === 0 ? (
            <div className="max-w-prose py-10">
              <p className="display text-3xl">No encontramos películas</p>
              <p className="mt-2 text-fog">
                {filtered
                  ? "Probá con otro título o quitá los filtros."
                  : "Esta página está fuera del catálogo."}
              </p>
              <button
                type="button"
                onClick={() => update({ q: "", genre: "" })}
                className="mt-4 rounded-sm border border-edge px-3 py-2 text-sm hover:border-fog"
              >
                Ver todo el catálogo
              </button>
            </div>
          ) : (
            <div className={`${GRID} ${movies.isPlaceholderData ? "opacity-60" : ""}`}>
              {movies.data.items.map((movie) => (
                <MovieCard key={movie.id} movie={movie} />
              ))}
            </div>
          )}
        </div>

        <Pagination
          page={query.page}
          totalPages={totalPages}
          onChange={(page) => {
            update({ page });
            window.scrollTo({ top: 0 });
          }}
        />
      </section>
    </>
  );
}
