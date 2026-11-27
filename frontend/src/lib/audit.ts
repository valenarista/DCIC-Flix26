import type { AuditAction, AuditRun } from "../api/types";

type Entity = "movie" | "review";

/** PLAN.md §6.2. Los ids son los de `audit_events`; las descripciones son texto de la UI. */
const RULES: Record<string, { entity: Entity | null; label: string }> = {
  M01: { entity: "movie", label: "Espacios espurios en el título" },
  M02: { entity: "movie", label: "Año inválido o posterior al estreno" },
  M03: { entity: "movie", label: "Duración corrupta" },
  M04: { entity: "movie", label: "Géneros como texto o con espacios" },
  M05: { entity: "movie", label: "Rating de IMDb mal formado" },
  M06: { entity: "movie", label: "Fecha de estreno que no es fecha" },
  M07: { entity: "movie", label: "Películas duplicadas" },
  M08: { entity: "movie", label: "Votos de IMDb como texto" },
  M09: { entity: "movie", label: "Clasificación con mayúsculas inconsistentes" },
  R01: { entity: "review", label: "Fecha que no es fecha" },
  R02: { entity: "review", label: "Película apuntando a un duplicado" },
  R03: { entity: "review", label: "Reseña huérfana" },
  R04: { entity: "review", label: "Comentario basura" },
  R05: { entity: "review", label: "Voto duplicado de usuario y película" },
  R06: { entity: "review", label: "Rating con tipo o rango inválido" },
  R07: { entity: "review", label: "Fecha futura" },
  R08: { entity: "review", label: "Usuario fuera del universo del enunciado" },
  L01: { entity: "review", label: "Reseña sin rating: lo infiere el LLM" },
  UNCLASSIFIED: { entity: null, label: "Anomalía que ninguna regla explica" },
};

export const ACTION_LABELS: Record<AuditAction, string> = {
  updated: "Corregida",
  deleted: "Eliminada",
  merged: "Fusionada",
  imputed: "Imputada",
  remapped: "Remapeada",
  flagged: "Marcada",
};

export const ENTITY_LABELS: Record<Entity, string> = { movie: "Película", review: "Reseña" };

export const STEP_LABELS: Record<string, string> = {
  diagnosis: "Diagnóstico",
  movies: "Películas",
  reviews: "Reseñas",
  imputation: "Imputación con el LLM",
  validation: "Validación final",
  publication: "Publicación",
};

export interface RuleRow {
  rule: string;
  label: string;
  entity: Entity | null;
  /** Lo que contó el diagnóstico sobre el crudo. */
  before: number;
  fixed: number;
  /** Detectadas y no corregidas: quedan en el catálogo con su motivo en `audit_events`. */
  flagged: number;
  /** Lo que los mismos detectores encuentran en el catálogo ya tratado. */
  after: number;
  /** Detectadas en el crudo que otra regla eliminó antes de que esta las tratara: R08 y R03
   * borran reseñas antes del remapeo de R02 o de marcar las fechas de R07 (PLAN.md §6.1). */
  removedEarlier: number;
  actions: [AuditAction, number][];
}

const PREFIX_ORDER = ["M", "R", "L", "U"];

function ruleOrder(rule: string): [number, string] {
  return [PREFIX_ORDER.indexOf(rule[0]), rule];
}

export function ruleRows(run: AuditRun): RuleRow[] {
  const detectors = run.postconditions?.detectors ?? {};
  const rules = new Set([
    ...Object.keys(run.diagnosis),
    ...Object.keys(run.corrections),
    ...Object.keys(detectors),
  ]);
  return [...rules]
    .sort((a, b) => {
      const [pa, ra] = ruleOrder(a);
      const [pb, rb] = ruleOrder(b);
      return pa - pb || ra.localeCompare(rb);
    })
    .map((rule) => {
      const counts = run.corrections[rule] ?? {};
      const actions = Object.entries(counts) as [AuditAction, number][];
      const flagged = counts.flagged ?? 0;
      const fixed = actions.reduce((sum, [action, n]) => sum + (action === "flagged" ? 0 : n), 0);
      const before = run.diagnosis[rule] ?? 0;
      return {
        rule,
        label: RULES[rule]?.label ?? rule,
        entity: RULES[rule]?.entity ?? null,
        before,
        fixed,
        flagged,
        after: detectors[rule] ?? 0,
        // L01 trata más de lo que detectó (también recibe lo que R06 deja en null): no resta.
        removedEarlier: Math.max(0, before - fixed - flagged),
        actions,
      };
    });
}

export function formatSeconds(seconds: number): string {
  if (seconds < 60) return `${seconds.toLocaleString("es-AR", { maximumFractionDigits: 1 })} s`;
  const minutes = Math.floor(seconds / 60);
  const rest = Math.round(seconds % 60);
  return rest === 0 ? `${minutes} min` : `${minutes} min ${rest} s`;
}

export function runSeconds(run: AuditRun): number | null {
  if (run.finished_at === null) return null;
  return (Date.parse(run.finished_at) - Date.parse(run.started_at)) / 1000;
}

export function formatPercent(value: number | null): string {
  return value === null ? "—" : `${Math.round(value * 100)} %`;
}
