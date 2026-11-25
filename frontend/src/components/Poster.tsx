import { useState } from "react";
import { posterHue } from "../lib/posterHue";

interface PosterProps {
  title: string;
  year: number | null;
  src: string | null;
}

/** Muchos pósters del dataset están rotos: sin imagen, se arma uno con el título y el año. */
export function Poster({ title, year, src }: PosterProps) {
  const [failed, setFailed] = useState(false);

  if (src && !failed) {
    return (
      <img
        src={src}
        alt=""
        loading="lazy"
        decoding="async"
        referrerPolicy="no-referrer"
        onError={() => setFailed(true)}
        className="aspect-[2/3] w-full bg-panel object-cover"
      />
    );
  }

  const hue = posterHue(title);
  return (
    <div
      className="flex aspect-[2/3] w-full flex-col justify-end p-3"
      style={{
        background: `linear-gradient(165deg, hsl(${hue} 34% 24%), hsl(${(hue + 40) % 360} 32% 11%))`,
      }}
    >
      <p className="display line-clamp-4 text-2xl">{title}</p>
      {year !== null && <p className="mt-1 text-xs text-fog">{year}</p>}
    </div>
  );
}
