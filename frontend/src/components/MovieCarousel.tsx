import { useEffect, useRef, useState } from "react";
import type { MovieSummary } from "../api/types";
import { MovieCard } from "./MovieCard";

interface CarouselItem {
  movie: MovieSummary;
  caption?: string | null;
}

export function MovieCarousel({ label, items }: { label: string; items: CarouselItem[] }) {
  const list = useRef<HTMLUListElement>(null);
  const [edges, setEdges] = useState({ prev: false, next: items.length > 2 });

  useEffect(() => {
    const element = list.current;
    if (!element) return;

    const update = () => {
      const prev = element.scrollLeft > 4;
      const next = element.scrollLeft + element.clientWidth < element.scrollWidth - 4;
      setEdges((current) =>
        current.prev === prev && current.next === next ? current : { prev, next },
      );
    };

    const frame = window.requestAnimationFrame(update);
    element.addEventListener("scroll", update, { passive: true });
    window.addEventListener("resize", update);
    return () => {
      window.cancelAnimationFrame(frame);
      element.removeEventListener("scroll", update);
      window.removeEventListener("resize", update);
    };
  }, [items]);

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
    <div role="region" aria-label={label} className="group/carousel relative">
      <ul
        ref={list}
        className="no-scrollbar flex snap-x snap-mandatory gap-4 overflow-x-auto px-0.5 pb-2 pt-0.5"
      >
        {items.map(({ movie, caption }) => (
          <li key={movie.id} className="w-40 shrink-0 snap-start sm:w-44">
            <MovieCard movie={movie} caption={caption} />
          </li>
        ))}
      </ul>

      <div
        aria-hidden="true"
        className={`pointer-events-none absolute inset-y-0 left-0 w-10 bg-gradient-to-r from-ink to-transparent transition-opacity duration-200 sm:w-14 ${edges.prev ? "opacity-100" : "opacity-0"}`}
      />
      <div
        aria-hidden="true"
        className={`pointer-events-none absolute inset-y-0 right-0 w-10 bg-gradient-to-l from-ink to-transparent transition-opacity duration-200 sm:w-14 ${edges.next ? "opacity-100" : "opacity-0"}`}
      />

      {edges.prev && <ScrollArrow direction={-1} label="Anteriores" onClick={() => scroll(-1)} />}
      {edges.next && <ScrollArrow direction={1} label="Siguientes" onClick={() => scroll(1)} />}
    </div>
  );
}

function ScrollArrow({
  direction,
  label,
  onClick,
}: {
  direction: -1 | 1;
  label: string;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      aria-label={label}
      onClick={onClick}
      className={`absolute top-[36%] z-10 hidden h-10 w-10 -translate-y-1/2 items-center justify-center rounded-full border border-edge bg-ink/85 text-bone shadow-lg backdrop-blur-sm transition-all duration-150 hover:scale-105 hover:border-tungsten hover:text-tungsten focus-visible:opacity-100 motion-reduce:transform-none motion-reduce:transition-none md:flex ${direction === -1 ? "left-2" : "right-2"}`}
    >
      <svg
        aria-hidden="true"
        viewBox="0 0 20 20"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        className="h-4 w-4"
      >
        <path
          strokeLinecap="round"
          strokeLinejoin="round"
          d={direction === -1 ? "M12.5 5 7.5 10l5 5" : "M7.5 5l5 5-5 5"}
        />
      </svg>
    </button>
  );
}
