import { Link } from "react-router";
import type { MovieSummary } from "../api/types";
import { posterHue } from "../lib/posterHue";
import { Poster } from "./Poster";

interface FeaturedMovieProps {
  movie: MovieSummary;
  eyebrow: string;
  caption?: string | null;
}

/** Tarjeta editorial compacta para destacar el primer título sin desplazar los carruseles. */
export function FeaturedMovie({ movie, eyebrow, caption }: FeaturedMovieProps) {
  const hue = posterHue(movie.title);

  return (
    <article className="animate-fade-up group relative overflow-hidden rounded-sm border border-edge/80 bg-panel/70 p-4 sm:p-6">
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-0"
        style={{
          background: `radial-gradient(ellipse 70% 100% at 12% 35%, hsl(${hue} 44% 26% / 0.32), transparent 68%)`,
        }}
      />
      <div className="relative flex flex-col gap-5 sm:flex-row sm:items-center sm:gap-7">
        <Link
          to={`/movies/${movie.id}`}
          className="w-28 shrink-0 overflow-hidden rounded-sm shadow-xl shadow-black/50 ring-1 ring-edge transition-shadow duration-300 group-hover:ring-tungsten motion-reduce:transition-none sm:w-36"
        >
          <Poster
            title={movie.title}
            year={movie.year}
            src={movie.poster}
            className="group-hover:scale-[1.035]"
          />
        </Link>
        <div className="min-w-0 flex-1">
          <p className="text-xs font-semibold uppercase tracking-wider text-tungsten">{eyebrow}</p>
          <h3 className="display mt-1.5 text-3xl sm:text-5xl">
            <Link to={`/movies/${movie.id}`} className="transition-colors hover:text-tungsten">
              {movie.title}
            </Link>
          </h3>
          <div className="mt-2.5 flex flex-wrap items-center gap-x-2.5 gap-y-1 text-sm text-fog">
            {movie.year !== null && <span>{movie.year}</span>}
            {movie.imdb_rating !== null && (
              <>
                {movie.year !== null && <span aria-hidden="true">·</span>}
                <span className="font-semibold text-tungsten" title="Puntaje de IMDb">
                  ★ {movie.imdb_rating.toFixed(1)}
                </span>
              </>
            )}
            {movie.genres.length > 0 && (
              <>
                {(movie.year !== null || movie.imdb_rating !== null) && (
                  <span aria-hidden="true">·</span>
                )}
                <span>{movie.genres.slice(0, 3).join(", ")}</span>
              </>
            )}
          </div>
          {caption && <p className="mt-2.5 max-w-prose text-sm italic text-bone/85">{caption}</p>}
          <div className="mt-4">
            <Link
              to={`/movies/${movie.id}`}
              className="inline-flex items-center gap-1.5 rounded-sm bg-bone px-4 py-2 text-sm font-semibold text-ink transition-colors hover:bg-tungsten"
            >
              <span>Ver ficha</span>
              <span aria-hidden="true">→</span>
            </Link>
          </div>
        </div>
      </div>
    </article>
  );
}
