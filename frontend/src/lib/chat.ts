import type { ChatRole, ChatStage, ChatStreamEvent, ChatTurn, MovieSummary } from "../api/types";

export const CHAT_HISTORY_LIMIT = 6;
export const CHAT_MESSAGE_MAX = 1000;
export const CHAT_TURN_MAX = 2000;

export const SUGGESTED_PROMPTS: readonly string[] = [
  "Recomendame una película de ciencia ficción de los 90 con un giro inesperado",
  "¿Qué tienen en común Inception e Interstellar?",
  "¿Qué película de suspenso me recomendás para ver hoy?",
];

export interface ChatMessage {
  id: string;
  role: ChatRole;
  content: string;
  movies?: MovieSummary[];
  stage?: ChatStage | null;
  streaming?: boolean;
  error?: string | null;
}

export function chatInputProblem(raw: string): string | null {
  const trimmed = raw.trim();
  if (!trimmed) return "Escribí una consulta para empezar.";
  if (trimmed.length > CHAT_MESSAGE_MAX) {
    return `La consulta no puede superar los ${CHAT_MESSAGE_MAX} caracteres.`;
  }
  return null;
}

/** Toma los últimos 6 turnos completos, excluyendo respuestas con error o en curso. */
export function buildChatHistory(messages: readonly ChatMessage[]): ChatTurn[] {
  return messages
    .filter((msg) => !msg.streaming && !msg.error && msg.content.trim().length > 0)
    .slice(-CHAT_HISTORY_LIMIT)
    .map((msg) => ({ role: msg.role, content: msg.content.trim().slice(0, CHAT_TURN_MAX) }));
}

export function stageLabel(stage: ChatStage | null | undefined): string {
  switch (stage) {
    case "analyzing":
      return "Analizando tu consulta…";
    case "searching":
      return "Buscando en el catálogo…";
    case "generating":
      return "Escribiendo respuesta…";
    default:
      return "Preparando respuesta…";
  }
}

function parseFrame(block: string): ChatStreamEvent | null {
  let eventName = "";
  const dataLines: string[] = [];

  for (const line of block.split("\n")) {
    if (!line || line.startsWith(":")) continue;
    if (line.startsWith("event:")) {
      eventName = line.slice(6).trim();
    } else if (line.startsWith("data:")) {
      const rest = line.slice(5);
      dataLines.push(rest.startsWith(" ") ? rest.slice(1) : rest);
    }
  }

  if (!eventName || dataLines.length === 0) return null;

  let payload: unknown;
  try {
    payload = JSON.parse(dataLines.join("\n"));
  } catch {
    return null;
  }

  if (typeof payload !== "object" || payload === null) return null;
  const record = payload as Record<string, unknown>;

  if (eventName === "status" && typeof record.stage === "string") {
    if (
      record.stage === "analyzing" ||
      record.stage === "searching" ||
      record.stage === "generating"
    ) {
      return { type: "status", stage: record.stage };
    }
  }
  if (eventName === "token" && typeof record.text === "string") {
    return { type: "token", text: record.text };
  }
  if (eventName === "done") {
    const movieIds = Array.isArray(record.movie_ids)
      ? record.movie_ids.filter((id): id is string => typeof id === "string")
      : [];
    const movies = Array.isArray(record.movies) ? (record.movies as MovieSummary[]) : [];
    return { type: "done", movie_ids: movieIds, movies };
  }
  if (
    eventName === "error" &&
    typeof record.code === "string" &&
    typeof record.message === "string"
  ) {
    return { type: "error", code: record.code, message: record.message };
  }
  return null;
}

/** Parser incremental de SSE sobre POST: tolera chunks partidos a mitad de línea o evento. */
export function createSseParser(onEvent: (event: ChatStreamEvent) => void) {
  let buffer = "";

  const flush = (final: boolean) => {
    const normalized = buffer.replace(/\r\n/g, "\n");
    const parts = normalized.split("\n\n");
    // Con un `\r` suelto al final del chunk conviene esperar el siguiente byte por si forma `\r\n`.
    buffer = final ? "" : (parts.pop() ?? "");

    for (const block of parts) {
      const parsed = parseFrame(block);
      if (parsed) onEvent(parsed);
    }
  };

  return {
    feed(chunk: string) {
      buffer += chunk;
      flush(false);
    },
    finish() {
      if (buffer.trim()) flush(true);
      else buffer = "";
    },
  };
}
