export function Skeleton({ className = "" }: { className?: string }) {
  return (
    <div
      aria-hidden="true"
      className={`animate-pulse rounded-sm bg-edge/60 motion-reduce:animate-none ${className}`}
    />
  );
}
