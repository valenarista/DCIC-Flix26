type Phase = "CURATING" | "INDEXING" | "READY" | "DEGRADED";

export interface SystemStatus {
  phase: Phase;
  message: string;
  curation: { status: string; step: string | null; progress: number | null };
  recommender: { status: string };
  features: {
    browse: boolean;
    recommendations: boolean;
    interactions: boolean;
    translation: boolean;
    chat: boolean;
  };
}

export async function fetchStatus(): Promise<SystemStatus> {
  const response = await fetch("/api/status");
  if (!response.ok) {
    throw new Error(`GET /api/status respondió ${response.status}`);
  }
  return response.json();
}
