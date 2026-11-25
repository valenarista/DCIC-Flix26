import type { InteractionStatus } from "../api/types";

// Los mismos límites que valida el gateway (D10).
const TEXT_MIN = 10;
export const TEXT_MAX = 2000;

/** Consultas rápidas mientras lo normal es que se publique en segundos. */
const FAST_ATTEMPTS = 15;
const FAST_MS = 1000;
const SLOW_MS = 5000;

/** Lo que falta para poder enviar, o null si el voto es válido. */
export function voteProblem(rating: number | null, text: string): string | null {
  if (rating === null) return "Elegí un puntaje de 1 a 5 estrellas.";
  const length = text.trim().length;
  if (length < TEXT_MIN) return `Escribí al menos ${TEXT_MIN} caracteres.`;
  if (length > TEXT_MAX) return `La reseña no puede superar los ${TEXT_MAX} caracteres.`;
  return null;
}

/** Cada cuánto preguntar por un voto: se deja de preguntar cuando ya tiene resultado. */
export function pollInterval(
  status: InteractionStatus["status"] | undefined,
  attempts: number,
): number | false {
  if (status === "persisted" || status === "rejected") return false;
  return attempts < FAST_ATTEMPTS ? FAST_MS : SLOW_MS;
}

export function rejectionMessage(reason: string | null): string {
  if (reason === "UNKNOWN_MOVIE") return "Esta película ya no está en el catálogo.";
  if (reason === "UNKNOWN_USER") return "No reconocemos a este usuario.";
  return "No pudimos publicar tu reseña.";
}
