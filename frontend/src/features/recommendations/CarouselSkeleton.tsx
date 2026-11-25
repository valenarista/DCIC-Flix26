import { Skeleton } from "../../components/Skeleton";

export function CarouselSkeleton() {
  return (
    <div className="flex gap-4 overflow-hidden" aria-busy="true">
      {Array.from({ length: 6 }, (_, index) => (
        <Skeleton key={index} className="aspect-[2/3] w-44 shrink-0" />
      ))}
    </div>
  );
}
