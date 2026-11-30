import { useState } from "react";
import { posterHue } from "../lib/posterHue";

interface PosterProps {
  title: string;
  year: number | null;
  src: string | null;
  className?: string;
}

type ImageStatus = "loading" | "loaded" | "failed";

/** Muchos pósters del dataset están rotos: sin imagen, se arma uno con el título y el año. */
export function Poster({ title, year, src, className = "" }: PosterProps) {
  const [imageState, setImageState] = useState<{ src: string | null; status: ImageStatus }>({
    src,
    status: "loading",
  });
  const status: ImageStatus = imageState.src === src ? imageState.status : "loading";

  if (src && status !== "failed") {
    return (
      <div className="relative aspect-[2/3] w-full overflow-hidden bg-panel">
        {status === "loading" && (
          <div aria-hidden="true" className="skeleton-shimmer absolute inset-0" />
        )}
        <img
          src={src}
          alt=""
          loading="lazy"
          decoding="async"
          referrerPolicy="no-referrer"
          onLoad={() => setImageState({ src, status: "loaded" })}
          onError={() => setImageState({ src, status: "failed" })}
          className={`h-full w-full object-cover transition-[opacity,transform] duration-300 ease-out motion-reduce:transform-none motion-reduce:transition-none ${status === "loaded" ? "opacity-100" : "opacity-0"} ${className}`}
        />
      </div>
    );
  }

  const hue = posterHue(title);
  return (
    <div
      className={`relative flex aspect-[2/3] w-full flex-col justify-end overflow-hidden p-3 ring-1 ring-inset ring-bone/10 transition-transform duration-300 ease-out motion-reduce:transform-none motion-reduce:transition-none ${className}`}
      style={{
        background: `linear-gradient(165deg, hsl(${hue} 34% 24%), hsl(${(hue + 40) % 360} 32% 11%))`,
      }}
    >
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 bg-gradient-to-t from-black/45 via-transparent to-black/15"
      />
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-2 border border-bone/10"
      />
      <p className="display relative line-clamp-4 text-2xl">{title}</p>
      {year !== null && <p className="relative mt-1 text-xs text-fog">{year}</p>}
    </div>
  );
}
