import { createSseParser } from "../lib/chat";
import { ApiError } from "./http";
import type { ChatRequest, ChatStreamEvent } from "./types";

/** Abre el stream SSE de `POST /api/chat` y entrega cada evento a medida que llega. */
export async function streamChat(
  body: ChatRequest,
  onEvent: (event: ChatStreamEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const response = await fetch("/api/chat", {
    method: "POST",
    headers: {
      Accept: "text/event-stream",
      "Content-Type": "application/json",
    },
    body: JSON.stringify(body),
    signal,
  });

  if (!response.ok) {
    const payload = await response.json().catch(() => null);
    throw new ApiError(
      response.status,
      payload?.error?.code ?? "HTTP_ERROR",
      payload?.error?.message ??
        (response.status >= 500
          ? "El asistente no está disponible por ahora. Probá de nuevo en unos segundos."
          : "No pudimos enviar tu consulta."),
    );
  }

  if (!response.body) {
    throw new ApiError(502, "EMPTY_STREAM", "El servidor cerró la respuesta sin contenido.");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  const parser = createSseParser(onEvent);

  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      parser.feed(decoder.decode(value, { stream: true }));
    }
    parser.feed(decoder.decode());
    parser.finish();
  } finally {
    reader.releaseLock();
  }
}
