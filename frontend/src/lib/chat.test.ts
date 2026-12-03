import { describe, expect, it } from "vitest";
import type { ChatStreamEvent } from "../api/types";
import {
  buildChatHistory,
  CHAT_HISTORY_LIMIT,
  CHAT_MESSAGE_MAX,
  CHAT_TURN_MAX,
  chatInputProblem,
  createSseParser,
  stageLabel,
  type ChatMessage,
} from "./chat";

describe("chat helpers", () => {
  it("valida mensajes vacíos o demasiado largos", () => {
    expect(chatInputProblem("")).toMatch(/Escribí/);
    expect(chatInputProblem("   \n  ")).toMatch(/Escribí/);
    expect(chatInputProblem("x".repeat(CHAT_MESSAGE_MAX + 1))).toMatch(/superar/);
    expect(chatInputProblem("Recomendame algo de los 90")).toBeNull();
  });

  it("recorta el historial a 6 turnos completos y descarta errores o streams en curso", () => {
    const messages: ChatMessage[] = [
      ...Array.from({ length: 8 }, (_, index) => ({
        id: `m-${index}`,
        role: (index % 2 === 0 ? "user" : "assistant") as "user" | "assistant",
        content: `  turno ${index}  `,
      })),
      { id: "err", role: "assistant", content: "parcial", error: "falló" },
      { id: "live", role: "assistant", content: "escribiendo", streaming: true },
      { id: "empty", role: "assistant", content: "   " },
    ];

    const history = buildChatHistory(messages);
    expect(history).toHaveLength(CHAT_HISTORY_LIMIT);
    expect(history.map((turn) => turn.content)).toEqual([
      "turno 2",
      "turno 3",
      "turno 4",
      "turno 5",
      "turno 6",
      "turno 7",
    ]);
  });

  it("trunca turnos que superan el máximo del contrato para evitar 422", () => {
    const history = buildChatHistory([
      { id: "long", role: "assistant", content: `  ${"x".repeat(CHAT_TURN_MAX + 500)}  ` },
    ]);

    expect(history).toEqual([{ role: "assistant", content: "x".repeat(CHAT_TURN_MAX) }]);
  });

  it("describe las etapas del RAG en español", () => {
    expect(stageLabel("analyzing")).toMatch(/Analizando/);
    expect(stageLabel("searching")).toMatch(/Buscando/);
    expect(stageLabel("generating")).toMatch(/Escribiendo/);
    expect(stageLabel(null)).toMatch(/Preparando/);
  });
});

describe("createSseParser", () => {
  it("rearma eventos partidos entre chunks arbitrarios e ignora heartbeats", () => {
    const events: ChatStreamEvent[] = [];
    const parser = createSseParser((event) => events.push(event));

    const stream = [
      ": heartbeat\n\nevent: sta",
      'tus\ndata: {"stage":"searching"}\n\nevent: tok',
      'en\ndata: {"text":"Te recomiendo "}\r\n\r\n',
      'event: token\ndata: {"text":"Dark City."}\n\n',
      'event: done\ndata: {"movie_ids":["573a1390f29313caabcd0002"],"movies":[{"id":"573a1390f29313caabcd0002","title":"Dark City","year":1998,"genres":["Sci-Fi"],"poster":null,"imdb_rating":7.7}]}',
    ];
    for (const chunk of stream) parser.feed(chunk);
    parser.finish();

    expect(events).toEqual([
      { type: "status", stage: "searching" },
      { type: "token", text: "Te recomiendo " },
      { type: "token", text: "Dark City." },
      {
        type: "done",
        movie_ids: ["573a1390f29313caabcd0002"],
        movies: [
          {
            id: "573a1390f29313caabcd0002",
            title: "Dark City",
            year: 1998,
            genres: ["Sci-Fi"],
            poster: null,
            imdb_rating: 7.7,
          },
        ],
      },
    ]);
  });

  it("parsea eventos de error e ignora payloads inválidos sin romper", () => {
    const events: ChatStreamEvent[] = [];
    const parser = createSseParser((event) => events.push(event));

    parser.feed(
      'event: token\ndata: not-json\n\nevent: error\ndata: {"code":"LLM_UNAVAILABLE","message":"Sin LLM"}\n\n',
    );
    parser.finish();

    expect(events).toEqual([{ type: "error", code: "LLM_UNAVAILABLE", message: "Sin LLM" }]);
  });
});
