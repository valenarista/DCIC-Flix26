import { useId, useState } from "react";

const SCALE = [1, 2, 3, 4, 5];

interface StarInputProps {
  value: number | null;
  onChange: (rating: number) => void;
}

/** Cinco radios nativos vestidos de estrellas: el teclado y los lectores de pantalla
 * funcionan sin código propio. */
export function StarInput({ value, onChange }: StarInputProps) {
  const [hover, setHover] = useState<number | null>(null);
  const name = useId();
  const shown = hover ?? value ?? 0;

  return (
    <fieldset>
      <legend className="text-sm text-fog">Tu puntaje</legend>
      <div className="mt-1 flex" onMouseLeave={() => setHover(null)}>
        {SCALE.map((star) => (
          <label key={star} className="cursor-pointer" onMouseEnter={() => setHover(star)}>
            <input
              type="radio"
              name={name}
              value={star}
              checked={value === star}
              onChange={() => onChange(star)}
              aria-label={`${star} de 5 estrellas`}
              className="peer sr-only"
            />
            <span
              aria-hidden="true"
              className={`block rounded-sm px-1 text-3xl transition-all duration-150 hover:scale-115 active:scale-95 peer-focus-visible:outline-2 peer-focus-visible:outline-tungsten motion-reduce:transform-none motion-reduce:transition-none ${star <= shown ? "text-tungsten" : "text-fog/50"}`}
            >
              ★
            </span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}
