import type { ReactNode } from "react";

type Tone = "neutral" | "ok" | "warn";

const TONES: Record<Tone, string> = {
  neutral: "bg-edge text-bone",
  ok: "bg-signal/15 text-signal",
  warn: "bg-tungsten/15 text-tungsten",
};

export function Badge({ tone = "neutral", children }: { tone?: Tone; children: ReactNode }) {
  return (
    <span className={`inline-flex rounded-sm px-2 py-0.5 text-xs font-semibold ${TONES[tone]}`}>
      {children}
    </span>
  );
}
