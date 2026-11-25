import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../api/http";
import { fetchTranslation } from "../api/translate";
import { createLimiter } from "./limiter";
import {
  LANGUAGE_NAMES,
  TARGET_LANGS,
  isLanguage,
  isTranslatable,
  shownLanguage,
  toggleTarget,
} from "./translate";

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason: unknown) => void;
  const promise = new Promise<T>((ok, fail) => {
    resolve = ok;
    reject = fail;
  });
  return { promise, resolve, reject };
}

const flush = () => new Promise((resolve) => setTimeout(resolve, 0));

describe("idiomas de traducción", () => {
  it("ofrece la suite de D7 con nombres en español", () => {
    expect(TARGET_LANGS).toEqual(["es", "pt", "fr", "it", "de"]);
    expect(LANGUAGE_NAMES.es).toBe("español");
    expect(LANGUAGE_NAMES.de).toBe("alemán");
  });

  it("solo acepta como guardado un idioma conocido", () => {
    expect(isLanguage("original")).toBe(true);
    expect(isLanguage("pt")).toBe(true);
    expect(isLanguage("en")).toBe(false);
    expect(isLanguage(null)).toBe(false);
  });
});

describe("idioma que muestra la ficha", () => {
  it("sigue al selector global", () => {
    expect(shownLanguage("original", null, true)).toBeNull();
    expect(shownLanguage("fr", null, true)).toBe("fr");
  });

  it("con la traducción bloqueada se ve siempre el original", () => {
    expect(shownLanguage("fr", null, false)).toBeNull();
    expect(shownLanguage("original", { global: "original", shown: "es" }, false)).toBeNull();
  });

  it("el toggle manda mientras el global sea el mismo con el que se tocó", () => {
    expect(shownLanguage("original", { global: "original", shown: "es" }, true)).toBe("es");
    expect(shownLanguage("it", { global: "it", shown: "original" }, true)).toBeNull();
  });

  it("si después se cambia el selector, manda el selector", () => {
    expect(shownLanguage("de", { global: "it", shown: "original" }, true)).toBe("de");
    expect(shownLanguage("original", { global: "pt", shown: "pt" }, true)).toBeNull();
  });

  it("el toggle traduce al idioma global, o a español si no hay uno elegido", () => {
    expect(toggleTarget("original")).toBe("es");
    expect(toggleTarget("pt")).toBe("pt");
  });
});

describe("textos traducibles", () => {
  it("no pide nada para textos vacíos o más largos que el límite del contrato", () => {
    expect(isTranslatable(null)).toBe(false);
    expect(isTranslatable("   ")).toBe(false);
    expect(isTranslatable("x".repeat(10_001))).toBe(false);
    expect(isTranslatable("x".repeat(10_000))).toBe(true);
    expect(isTranslatable("A great movie.")).toBe(true);
  });
});

describe("createLimiter", () => {
  it("no deja más tareas en curso que el máximo y respeta el orden de llegada", async () => {
    const run = createLimiter(2);
    const tasks = [deferred<string>(), deferred<string>(), deferred<string>()];
    const started: number[] = [];
    const results = tasks.map((task, index) =>
      run(() => {
        started.push(index);
        return task.promise;
      }),
    );

    expect(started).toEqual([0, 1]);
    tasks[1].resolve("b");
    await flush();
    expect(started).toEqual([0, 1, 2]);
    tasks[0].resolve("a");
    tasks[2].resolve("c");
    expect(await Promise.all(results)).toEqual(["a", "b", "c"]);
  });

  it("una tarea que falla libera su lugar", async () => {
    const run = createLimiter(1);
    const failing = run(() => Promise.reject(new Error("boom")));
    const next = run(() => Promise.resolve("ok"));
    await expect(failing).rejects.toThrow("boom");
    expect(await next).toBe("ok");
  });

  it("una tarea abortada mientras espera sale de la cola sin ejecutarse", async () => {
    const run = createLimiter(1);
    const first = deferred<string>();
    const controller = new AbortController();
    const task = vi.fn(() => Promise.resolve("no"));
    const third = vi.fn(() => Promise.resolve("sí"));

    const running = run(() => first.promise);
    const aborted = run(task, controller.signal);
    const after = run(third);
    controller.abort(new Error("cancelada"));
    await expect(aborted).rejects.toThrow("cancelada");

    first.resolve("primera");
    expect(await running).toBe("primera");
    expect(await after).toBe("sí");
    expect(task).not.toHaveBeenCalled();
  });

  it("una tarea ya abortada no se ejecuta", async () => {
    const run = createLimiter(1);
    const task = vi.fn(() => Promise.resolve("no"));
    await expect(run(task, AbortSignal.abort(new Error("antes")))).rejects.toThrow("antes");
    expect(task).not.toHaveBeenCalled();
  });
});

describe("fetchTranslation", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  function respond(status: number, body: unknown) {
    return new Response(JSON.stringify(body), {
      status,
      headers: { "Content-Type": "application/json" },
    });
  }

  it("pide un texto por vez con el contrato del gateway y devuelve la traducción", async () => {
    const fetchMock = vi.fn(async () =>
      respond(200, { target_lang: "es", items: [{ key: "text", text: "Una gran película." }] }),
    );
    vi.stubGlobal("fetch", fetchMock);

    expect(await fetchTranslation("A great movie.", "es")).toBe("Una gran película.");
    const [path, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(path).toBe("/api/translate");
    expect(init.method).toBe("POST");
    expect(JSON.parse(init.body as string)).toEqual({
      items: [{ key: "text", text: "A great movie." }],
      target_lang: "es",
    });
  });

  it("devuelve null si el modelo no dio una traducción válida", async () => {
    vi.stubGlobal("fetch", async () => respond(200, { target_lang: "fr", items: [] }));
    expect(await fetchTranslation("A great movie.", "fr")).toBeNull();
  });

  it("propaga el código de error del gateway", async () => {
    vi.stubGlobal("fetch", async () =>
      respond(503, {
        error: {
          code: "CATALOG_NOT_READY",
          message: "La traducción se habilita cuando el catálogo está curado",
        },
      }),
    );
    const failure = fetchTranslation("A great movie.", "es");
    await expect(failure).rejects.toBeInstanceOf(ApiError);
    await expect(failure).rejects.toMatchObject({ status: 503, code: "CATALOG_NOT_READY" });
  });

  it("no tiene más de 3 pedidos en vuelo, aunque la página pida muchos", async () => {
    const pending: ((response: Response) => void)[] = [];
    vi.stubGlobal("fetch", () => new Promise<Response>((resolve) => pending.push(resolve)));

    const texts = Array.from({ length: 8 }, (_, index) => `Review number ${index}`);
    const results = texts.map((text) => fetchTranslation(text, "it"));
    await flush();
    expect(pending).toHaveLength(3);

    for (let answered = 0; answered < texts.length; answered++) {
      pending[answered](
        respond(200, { target_lang: "it", items: [{ key: "text", text: `t${answered}` }] }),
      );
      await flush();
      expect(pending.length).toBe(Math.min(texts.length, answered + 1 + 3));
    }
    expect(await Promise.all(results)).toEqual(texts.map((_, index) => `t${index}`));
  });

  it("un pedido cancelado mientras espera no llega al gateway", async () => {
    const pending: ((response: Response) => void)[] = [];
    const fetchMock = vi.fn(() => new Promise<Response>((resolve) => pending.push(resolve)));
    vi.stubGlobal("fetch", fetchMock);

    const busy = ["a", "b", "c"].map((text) => fetchTranslation(text, "de"));
    const controller = new AbortController();
    const cancelled = fetchTranslation("d", "de", controller.signal);
    controller.abort(new DOMException("Aborted", "AbortError"));
    await expect(cancelled).rejects.toThrow("Aborted");

    pending.forEach((resolve) =>
      resolve(respond(200, { target_lang: "de", items: [{ key: "text", text: "ok" }] })),
    );
    await Promise.all(busy);
    await flush();
    expect(fetchMock).toHaveBeenCalledTimes(3);
  });
});
