import { useEffect, useState, type ReactNode } from "react";
import { Link, Navigate, useLocation, useParams } from "react-router";
import { useMovie } from "../api/catalog";
import { ApiError } from "../api/http";
import type { Movie } from "../api/types";
import { Poster } from "../components/Poster";
import { QueryError } from "../components/QueryError";
import { Skeleton } from "../components/Skeleton";
import { SimilarSection } from "../features/recommendations/SimilarSection";
import { ReviewsSection } from "../features/reviews/ReviewsSection";
import {
  TranslationNote,
  TranslationToggle,
  useTranslatedText,
} from "../features/translate/translation";
import { VoteSection } from "../features/vote/VoteSection";
import { formatDate, formatRuntime } from "../lib/format";
import { posterHue } from "../lib/posterHue";
import {
  shownLanguage,
  type Language,
  type LanguageOverride,
  type TargetLang,
} from "../lib/translate";
import { useChatControl } from "../state/chat";
import { useLanguage } from "../state/language";
import { useSystemStatus } from "../state/status";

// A partir de este largo la sinopsis se recorta para no empujar el resto fuera de la vista.
const LONG_PLOT = 420;

export function MoviePage() {
  const { movieId = "" } = useParams();
  const { search } = useLocation();
  const { data: movie, error, isPending, refetch } = useMovie(movieId);
  const { language } = useLanguage();
  const { status } = useSystemStatus();
  const { askChat } = useChatControl();
  // El toggle vale para la película en que se tocó: al pasar a otra manda el selector global.
  const [override, setOverride] = useState<(LanguageOverride & { movieId: string }) | null>(null);
  const enabled = status?.features.translation ?? false;
  const chatEnabled = Boolean(status?.features.chat);
  const lang = shownLanguage(language, override?.movieId === movieId ? override : null, enabled);

  // Al pasar a una película similar se vuelve arriba. Con llaves: en navegadores nuevos
  // `scrollTo` devuelve una Promise y React la tomaría como función de limpieza.
  useEffect(() => {
    window.scrollTo({ top: 0 });
  }, [movieId]);

  if (isPending) return <MovieSkeleton />;
  if (error) {
    return error instanceof ApiError && error.status === 404 ? (
      <MovieNotFound />
    ) : (
      <QueryError error={error} onRetry={() => void refetch()} />
    );
  }
  // El id era de una copia fusionada por la curación: la URL pasa a la película canónica.
  if (movie.id !== movieId) return <Navigate to={`/movies/${movie.id}${search}`} replace />;

  const hue = posterHue(movie.title);

  return (
    <article key={movie.id} className="animate-fade-up">
      <title>{`${movie.title} | DCIC-Flix26`}</title>
      <Link
        to="/"
        className="mb-6 inline-flex items-center gap-1.5 text-sm text-fog transition-colors hover:text-tungsten"
      >
        <span aria-hidden="true">←</span>
        <span>Volver al catálogo</span>
      </Link>
      <div className="relative grid gap-8 md:grid-cols-[18rem_1fr]">
        <div
          aria-hidden="true"
          className="pointer-events-none absolute -inset-x-4 -top-8 bottom-0 -z-10 opacity-80 sm:-inset-x-6"
          style={{
            background: `radial-gradient(ellipse 65% 85% at 18% 22%, hsl(${hue} 42% 24% / 0.28), transparent 72%)`,
          }}
        />
        <div className="w-52 max-w-full overflow-hidden rounded-sm shadow-2xl shadow-black/60 ring-1 ring-edge md:w-auto md:self-start">
          <Poster key={movie.id} title={movie.title} year={movie.year} src={movie.poster} />
        </div>
        <Details key={movie.id} movie={movie} lang={lang}>
          <TranslationToggle
            global={language}
            shown={lang}
            enabled={enabled}
            onChange={(shown: Language) => setOverride({ movieId, global: language, shown })}
          />
          <div className="mt-3">
            <button
              type="button"
              disabled={!chatEnabled}
              title={
                chatEnabled
                  ? undefined
                  : "El chat cinéfilo se habilita cuando el catálogo y el modelo están listos"
              }
              onClick={() =>
                askChat(
                  `Contame brevemente qué hace especial a "${movie.title}" y recomendame películas parecidas del catálogo.`,
                )
              }
              className="inline-flex items-center gap-2 rounded-sm border border-tungsten/50 bg-panel/80 px-3 py-1.5 text-sm font-semibold text-bone transition-colors hover:border-tungsten hover:bg-tungsten hover:text-ink disabled:cursor-not-allowed disabled:opacity-50 disabled:hover:border-tungsten/50 disabled:hover:bg-panel/80 disabled:hover:text-bone"
            >
              <svg
                aria-hidden="true"
                viewBox="0 0 20 20"
                fill="currentColor"
                className="h-4 w-4 shrink-0"
              >
                <path d="M3.5 4A1.5 1.5 0 0 0 2 5.5v7A1.5 1.5 0 0 0 3.5 14H6v2.75a.5.5 0 0 0 .82.38L10.6 14h5.9a1.5 1.5 0 0 0 1.5-1.5v-7A1.5 1.5 0 0 0 16.5 4h-13Z" />
              </svg>
              <span>Preguntar en el chat sobre esta película</span>
            </button>
          </div>
        </Details>
      </div>
      <SimilarSection movieId={movie.id} />
      <VoteSection movieId={movie.id} />
      <ReviewsSection movieId={movie.id} lang={lang} />
    </article>
  );
}

interface DetailsProps {
  movie: Movie;
  lang: TargetLang | null;
  children: ReactNode;
}

function Details({ movie, lang, children }: DetailsProps) {
  const { rating, votes } = movie.imdb;
  const meta = [
    movie.year !== null ? String(movie.year) : null,
    movie.runtime !== null ? formatRuntime(movie.runtime) : null,
    movie.rated ? `Clasificación ${movie.rated}` : null,
  ].filter((part): part is string => part !== null);

  return (
    <div className="min-w-0">
      <h1 className="display text-5xl sm:text-7xl">{movie.title}</h1>
      {meta.length > 0 && (
        <p className="mt-3 flex flex-wrap items-center gap-x-2.5 gap-y-1 text-fog">
          {meta.map((item, index) => (
            <span key={item} className="inline-flex items-center gap-2.5">
              {index > 0 && <span aria-hidden="true">·</span>}
              <span>{item}</span>
            </span>
          ))}
        </p>
      )}
      {rating !== null && (
        <p className="mt-3">
          <span className="text-xl font-semibold text-tungsten">★ {rating.toFixed(1)}</span>
          <span className="text-fog">
            {" "}
            en IMDb{votes !== null && `, ${votes.toLocaleString("es-AR")} votos`}
          </span>
        </p>
      )}
      {movie.genres.length > 0 && (
        <ul aria-label="Géneros" className="mt-4 flex flex-wrap gap-2">
          {movie.genres.map((genre) => (
            <li key={genre}>
              <Link
                to={`/?genre=${encodeURIComponent(genre)}`}
                className="inline-block rounded-sm border border-edge bg-panel/60 px-2.5 py-0.5 text-sm transition-colors hover:border-tungsten hover:bg-tungsten/10 hover:text-tungsten"
              >
                {genre}
              </Link>
            </li>
          ))}
        </ul>
      )}
      {movie.awards.text && (
        <p className="mt-4 inline-flex items-center gap-2 rounded-sm border border-tungsten/25 bg-tungsten/5 px-3 py-1.5 text-sm text-bone/95">
          <svg
            aria-hidden="true"
            viewBox="0 0 20 20"
            fill="currentColor"
            className="h-4 w-4 shrink-0 text-tungsten"
          >
            <path
              fillRule="evenodd"
              d="M10 1a.75.75 0 0 1 .68.43l2.06 4.44 4.86.6a.75.75 0 0 1 .42 1.29l-3.58 3.34.93 4.81a.75.75 0 0 1-1.1.8L10 14.34l-4.27 2.37a.75.75 0 0 1-1.1-.8l.93-4.81-3.58-3.34a.75.75 0 0 1 .42-1.29l4.86-.6L9.32 1.43A.75.75 0 0 1 10 1Z"
              clipRule="evenodd"
            />
          </svg>
          <span>{movie.awards.text}</span>
        </p>
      )}
      {children}
      <Plot text={movie.fullplot ?? movie.plot} lang={lang} />
      <Credits movie={movie} />
    </div>
  );
}

function Plot({ text: original, lang }: { text: string | null; lang: TargetLang | null }) {
  const [expanded, setExpanded] = useState(false);
  const translation = useTranslatedText(original, lang);
  const { text } = translation;
  if (!text) return <p className="mt-6 italic text-fog">Sin sinopsis.</p>;
  const long = text.length > LONG_PLOT;

  return (
    <div className="mt-6 max-w-prose" aria-busy={translation.state === "pending"}>
      <p
        lang={translation.state === "translated" ? (lang ?? undefined) : undefined}
        className={`leading-relaxed ${long && !expanded ? "line-clamp-5" : ""} ${translation.state === "pending" ? "opacity-60" : ""}`}
      >
        {text}
      </p>
      <TranslationNote translation={translation} />
      {long && (
        <button
          type="button"
          aria-expanded={expanded}
          onClick={() => setExpanded((value) => !value)}
          className="mt-2 text-sm text-fog underline underline-offset-2 hover:text-bone"
        >
          {expanded ? "Mostrar menos" : "Leer la sinopsis completa"}
        </button>
      )}
    </div>
  );
}

function Credits({ movie }: { movie: Movie }) {
  const rows: [string, string][] = [
    ["Dirección", movie.directors.join(", ")],
    ["Guion", movie.writers.join(", ")],
    ["Reparto", movie.cast.join(", ")],
    ["Países", movie.countries.join(", ")],
    ["Idiomas", movie.languages.join(", ")],
    ["Estreno", movie.released ? formatDate(movie.released) : ""],
  ];

  return (
    <dl className="mt-8 grid max-w-3xl gap-x-6 gap-y-2 text-sm sm:grid-cols-[7rem_1fr]">
      {rows
        .filter(([, value]) => value !== "")
        .map(([label, value]) => (
          <div key={label} className="contents">
            <dt className="text-fog">{label}</dt>
            <dd className="mb-2 sm:mb-0">{value}</dd>
          </div>
        ))}
    </dl>
  );
}

function MovieSkeleton() {
  return (
    <div className="grid gap-8 md:grid-cols-[18rem_1fr]" aria-busy="true">
      <Skeleton className="aspect-[2/3] w-52 max-w-full md:w-auto" />
      <div className="space-y-4">
        <Skeleton className="h-16 w-3/4" />
        <Skeleton className="h-5 w-1/3" />
        <Skeleton className="h-32" />
      </div>
    </div>
  );
}

function MovieNotFound() {
  return (
    <div className="max-w-prose py-10">
      <h1 className="display text-5xl">No encontramos esa película</h1>
      <p className="mt-3 text-fog">Puede que se haya quitado del catálogo.</p>
      <Link to="/" className="mt-5 inline-block underline underline-offset-2 hover:text-tungsten">
        Volver al catálogo
      </Link>
    </div>
  );
}
