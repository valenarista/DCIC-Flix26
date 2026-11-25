import { useRef } from "react";
import type { MovieSummary } from "../api/types";
import { MovieCard } from "./MovieCard";

interface CarouselItem {
  movie: MovieSummary;
  caption?: string | null;
}

export function MovieCarousel({ label, items }: { label: string; items: CarouselItem[] }) {
  const list = useRef<HTMLUListElement>(null);

  const scroll = (direction: 1 | -1) => {
    const element = list.current;
    if (!element) return;
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    element.scrollBy({
      left: direction * element.clientWidth * 0.8,
      behavior: reduced ? "auto" : "smooth",
    });
  };

  return (
    <div role="region" aria-label={label} className="relative">
      <ul ref={list} className="flex snap-x snap-mandatory gap-4 overflow-x-auto pb-3">
        {items.map(({ movie, caption }) => (
          <li key={movie.id} className="w-40 shrink-0 snap-start sm:w-44">
            <MovieCard movie={movie} caption={caption} />
          </li>
        ))}
      </ul>
      <div className="mt-1 hidden justify-end gap-2 md:flex">
        <ScrollButton label="Anteriores" onClick={() => scroll(-1)} />
        <ScrollButton label="Siguientes" onClick={() => scroll(1)} />
      </div>
    </div>
  );
}

function ScrollButton({ label, onClick }: { label: string; onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="rounded-sm border border-edge px-3 py-1 text-sm text-fog hover:border-fog hover:text-bone"
    >
      {label}
    </button>
  );
}
