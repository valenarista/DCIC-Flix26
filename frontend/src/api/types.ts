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
