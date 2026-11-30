import { useSearchParams } from "react-router";
import { REVIEWS_PAGE_SIZE, useMovieReviews } from "../../api/catalog";
import type { Review } from "../../api/types";
import { Badge } from "../../components/Badge";
import { Pagination } from "../../components/Pagination";
import { QueryError } from "../../components/QueryError";
import { Skeleton } from "../../components/Skeleton";
import { Stars } from "../../components/Stars";
import { formatDate, userInitials } from "../../lib/format";
import type { TargetLang } from "../../lib/translate";
import { TranslationNote, useTranslatedText } from "../translate/translation";

/** Reseñas históricas de la comunidad: se pueden leer en cualquier fase. */
export function ReviewsSection({ movieId, lang }: { movieId: string; lang: TargetLang | null }) {
  const [params, setParams] = useSearchParams();
  const page = Math.max(1, Number(params.get("reviews")) || 1);
  const { data, error, isPending, isPlaceholderData, refetch } = useMovieReviews(movieId, page);

  const goTo = (next: number) => {
    setParams(next === 1 ? {} : { reviews: String(next) });
    document.getElementById("resenas")?.scrollIntoView();
  };

  return (
    <section aria-labelledby="resenas" className="mt-14 max-w-3xl">
      <h2 id="resenas" className="display scroll-mt-24 text-4xl">
        Reseñas
      </h2>
      {data && <p className="mt-1 text-sm text-fog">{data.total} de la comunidad</p>}

      <div className="mt-5">
        {error ? (
          <QueryError error={error} onRetry={() => void refetch()} />
        ) : isPending ? (
          <div className="space-y-4" aria-busy="true">
            {Array.from({ length: 3 }, (_, index) => (
              <Skeleton key={index} className="h-24" />
            ))}
          </div>
        ) : data.items.length === 0 ? (
          <p className="text-fog">
            {data.total === 0
              ? "Todavía no hay reseñas de esta película."
              : "No hay reseñas en esta página."}
          </p>
        ) : (
          <ul className={`divide-y divide-edge ${isPlaceholderData ? "opacity-60" : ""}`}>
            {data.items.map((review) => (
              <ReviewItem key={review.id} review={review} lang={lang} />
            ))}
          </ul>
        )}
      </div>

      <Pagination
        page={page}
        totalPages={Math.ceil((data?.total ?? 0) / REVIEWS_PAGE_SIZE)}
        onChange={goTo}
      />
    </section>
  );
}

function ReviewItem({ review, lang }: { review: Review; lang: TargetLang | null }) {
  const translation = useTranslatedText(review.text, lang);
  const { text, state } = translation;

  return (
    <li className="py-5" aria-busy={state === "pending"}>
      <div className="flex items-start gap-3">
        <span
          aria-hidden="true"
          className="mt-0.5 inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-full border border-edge bg-panel text-xs font-bold text-bone"
        >
          {userInitials(review.user_name)}
        </span>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <h3 className="font-semibold">{review.user_name}</h3>
            {review.rating === null ? (
              <span className="text-sm text-fog">Sin calificación</span>
            ) : (
              <Stars rating={review.rating} />
            )}
            {review.rating_source === "llm" && (
              <Badge tone="warn">Calificación estimada por IA</Badge>
            )}
            {review.source === "user" && <Badge tone="ok">Nueva</Badge>}
            <span className="ml-auto text-sm text-fog">{formatDate(review.date)}</span>
          </div>
          <p
            lang={state === "translated" ? (lang ?? undefined) : undefined}
            className={`mt-2 max-w-prose leading-relaxed ${text ? "" : "italic text-fog"} ${state === "pending" ? "opacity-60" : ""}`}
          >
            {text || "Sin comentario."}
          </p>
          <TranslationNote translation={translation} />
        </div>
      </div>
    </li>
  );
}
