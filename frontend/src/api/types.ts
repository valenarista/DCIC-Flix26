/** Espejo de los esquemas públicos del gateway (services/gateway/app/schemas.py). */

export type Phase = "CURATING" | "INDEXING" | "READY" | "DEGRADED";

export interface Features {
  browse: boolean;
  recommendations: boolean;
  interactions: boolean;
  translation: boolean;
  chat: boolean;
}

export interface SystemStatus {
  phase: Phase;
  message: string;
  curation: { status: string; step: string | null; progress: number | null };
  recommender: { status: string };
  features: Features;
}

export interface Page<T> {
  items: T[];
  page: number;
  size: number;
  total: number;
}

export interface MovieSummary {
  id: string;
  title: string;
  year: number | null;
  genres: string[];
  poster: string | null;
  imdb_rating: number | null;
}

export interface Movie {
  id: string;
  title: string;
  year: number | null;
  runtime: number | null;
  genres: string[];
  directors: string[];
  writers: string[];
  cast: string[];
  countries: string[];
  languages: string[];
  rated: string | null;
  plot: string | null;
  fullplot: string | null;
  poster: string | null;
  released: string | null;
  imdb: { rating: number | null; votes: number | null };
  awards: { text: string | null };
}

export interface Review {
  id: string;
  user_name: string;
  rating: number | null;
  rating_source: "original" | "llm" | "user" | null;
  text: string | null;
  /** null cuando la fecha del crudo no se puede interpretar. */
  date: string | null;
  source: "seed" | "user";
}

export interface UserSummary {
  user_id: string;
  user_name: string;
  review_count: number;
}

interface Recommendation {
  movie: MovieSummary;
  score: number;
  explanation: string | null;
}

export interface RecommendationList {
  items: Recommendation[];
  fallback: boolean;
  model_version: string | null;
}

export interface InteractionStatus {
  interaction_id: string;
  status: "pending" | "persisted" | "rejected";
  reason: string | null;
}

export type AuditAction = "updated" | "deleted" | "merged" | "imputed" | "remapped" | "flagged";

/** `confusion[i][j]`: reseñas de i+1 estrellas que el modelo leyó como j+1. */
export interface RatingMetrics {
  n: number;
  exact: number | null;
  within_1: number | null;
  mae: number | null;
  unresolved: number;
  confusion: number[][];
}

interface Imputation {
  model: string;
  prompt_version: number;
  system_prompt: string;
  few_shot_ids: string[];
  reviews: number;
  texts: number;
  imputed: number;
  unresolved: number;
  stars: number[];
  template_agreement: RatingMetrics | null;
}

interface Calibration {
  model: string;
  prompt_version: number;
  per_star: number;
  metrics: RatingMetrics;
}

interface Postconditions {
  detectors: Record<string, number>;
  movies: number;
  reviews: number;
  unclassified: number;
  orphan_reviews: number;
  duplicate_votes: number;
}

export interface AuditRun {
  run_id: string;
  rules_version: number;
  status: "running" | "done" | "failed";
  started_at: string;
  finished_at: string | null;
  durations: Record<string, number>;
  diagnosis: Record<string, number>;
  corrections: Record<string, Partial<Record<AuditAction, number>>>;
  postconditions: Postconditions | null;
  imputation: Imputation | null;
  calibration: Calibration | null;
  error: string | null;
}

export interface AuditEvent {
  run_id: string;
  rule: string;
  entity: "movie" | "review";
  entity_id: string;
  action: AuditAction;
  before: Record<string, unknown>;
  after: Record<string, unknown>;
  evidence: Record<string, unknown> | null;
  ts: string;
}

export type ChatRole = "user" | "assistant";
export type ChatStage = "analyzing" | "searching" | "generating";

export interface ChatTurn {
  role: ChatRole;
  content: string;
}

export interface ChatRequest {
  message: string;
  history: ChatTurn[];
  user_id?: string | null;
}

export type ChatStreamEvent =
  | { type: "status"; stage: ChatStage }
  | { type: "token"; text: string }
  | { type: "done"; movie_ids: string[]; movies: MovieSummary[] }
  | { type: "error"; code: string; message: string };
