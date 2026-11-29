import { Link } from "react-router";
import type { MovieSummary } from "../api/types";
import { Poster } from "./Poster";

interface MovieCardProps {
  movie: MovieSummary;
  /** Por qué se sugiere, en las recomendaciones. */
  caption?: string | null;
}

/** El póster es la tarjeta: sin marcos ni sombras, solo el título y el año debajo. */
export function MovieCard({ movie, caption }: MovieCardProps) {
  return (
    <article className="group min-w-0">
      <Link to={`/movies/${movie.id}`} className="block">
        <div className="overflow-hidden rounded-sm ring-1 ring-edge transition-shadow duration-300 ease-out group-hover:shadow-lg group-hover:shadow-black/50 group-hover:ring-tungsten motion-reduce:transition-none">
          <Poster
            title={movie.title}
            year={movie.year}
            src={movie.poster}
            className="group-hover:scale-[1.035]"
          />
        </div>
        <h3 className="mt-2 line-clamp-2 text-sm font-semibold leading-snug transition-colors group-hover:text-tungsten">
          {movie.title}
        </h3>
      </Link>
      <p className="mt-0.5 flex justify-between text-xs text-fog">
        <span>{movie.year ?? "Sin año"}</span>
        {movie.imdb_rating !== null && (
          <span className="text-tungsten" title="Puntaje de IMDb">
            ★ {movie.imdb_rating.toFixed(1)}
          </span>
        )}
      </p>
      {caption && <p className="mt-1 text-xs italic leading-snug text-fog">{caption}</p>}
    </article>
  );
}
