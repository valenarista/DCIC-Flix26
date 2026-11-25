const SCALE = [1, 2, 3, 4, 5];

export function Stars({ rating }: { rating: number }) {
  return (
    <span role="img" aria-label={`${rating} de 5 estrellas`} className="tracking-wide">
      {SCALE.map((star) => (
        <span
          key={star}
          aria-hidden="true"
          className={star <= rating ? "text-tungsten" : "text-fog/50"}
        >
          ★
        </span>
      ))}
    </span>
  );
}
