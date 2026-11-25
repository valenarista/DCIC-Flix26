// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter, Route, Routes } from "react-router";
import type { Movie, Page, Review, SystemStatus } from "../../api/types";
import { Layout } from "../../components/Layout";
import { MoviePage } from "../../pages/MoviePage";
import { LanguageProvider } from "../../state/language";
import { StatusProvider } from "../../state/status";
import { UserProvider } from "../../state/user";

const PLOT = "A young wizard discovers his destiny.";
const REVIEW_A = "Loved every minute of it.";
const REVIEW_B = "Too long for my taste.";

const movie: Movie = {
  id: "m1",
  title: "The Wizard",
  year: 2001,
  runtime: 152,
  genres: ["Fantasy"],
  directors: ["Chris Columbus"],
  writers: [],
  cast: [],
  countries: [],
  languages: ["English"],
  rated: "PG",
  plot: PLOT,
  fullplot: null,
  poster: null,
  released: null,
  imdb: { rating: 7.6, votes: 1000 },
  awards: { text: null },
};

function review(id: string, text: string): Review {
  return {
    id,
    user_name: `User ${id}`,
    rating: 4,
    rating_source: "original",
    text,
    date: null,
    source: "seed",
  };
}

const reviews: Page<Review> = {
  items: [review("r1", REVIEW_A), review("r2", REVIEW_B)],
  page: 1,
  size: 10,
  total: 2,
};

function systemStatus(phase: SystemStatus["phase"]): SystemStatus {
  return {
    phase,
    message: "",
    curation: { status: phase === "CURATING" ? "running" : "done", step: null, progress: null },
    recommender: { status: "waiting" },
    features: {
      browse: true,
      recommendations: false,
      interactions: false,
      translation: phase !== "CURATING",
      chat: false,
    },
  };
}

/** El SSE de `/api/status/stream`: abre y manda la fase con la que arranca el test. */
class FakeEventSource {
  static instances: FakeEventSource[] = [];
  static initial: SystemStatus = systemStatus("INDEXING");
  onopen: (() => void) | null = null;
  onerror: (() => void) | null = null;
  private listeners: ((event: { data: string }) => void)[] = [];

  constructor() {
    FakeEventSource.instances.push(this);
    setTimeout(() => {
      this.onopen?.();
      this.emit(FakeEventSource.initial);
    }, 0);
  }

  addEventListener(_type: string, listener: (event: { data: string }) => void) {
    this.listeners.push(listener);
  }

  emit(status: SystemStatus) {
    this.listeners.forEach((listener) => listener({ data: JSON.stringify(status) }));
  }

  close() {}
}

interface TranslateCall {
  text: string;
  lang: string;
  answer: (translation: string | null) => void;
  fail: (status: number, code: string, message: string) => void;
}

let translateCalls: TranslateCall[];

function json(status: number, body: unknown) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

/** El gateway: catálogo fijo y cada `/api/translate` queda abierto hasta que el test responda. */
function fakeFetch(input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
  const url = String(input);
  if (url === "/api/movies/m1") return Promise.resolve(json(200, movie));
  if (url.startsWith("/api/movies/m1/reviews")) return Promise.resolve(json(200, reviews));
  if (url === "/api/translate") {
    const body = JSON.parse(init!.body as string);
    return new Promise((resolve, reject) => {
      init?.signal?.addEventListener("abort", () => reject(init.signal!.reason));
      translateCalls.push({
        text: body.items[0].text,
        lang: body.target_lang,
        answer: (translation) =>
          resolve(
            json(200, {
              target_lang: body.target_lang,
              items: translation === null ? [] : [{ key: "text", text: translation }],
            }),
          ),
        fail: (status, code, message) => resolve(json(status, { error: { code, message } })),
      });
    });
  }
  return Promise.resolve(json(404, { error: { code: "NOT_FOUND", message: "No existe" } }));
}

function renderMoviePage() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={queryClient}>
      <StatusProvider>
        <UserProvider>
          <LanguageProvider>
            <MemoryRouter initialEntries={["/movies/m1"]}>
              <Routes>
                <Route element={<Layout />}>
                  <Route path="movies/:movieId" element={<MoviePage />} />
                </Route>
              </Routes>
            </MemoryRouter>
          </LanguageProvider>
        </UserProvider>
      </StatusProvider>
    </QueryClientProvider>,
  );
}

const call = (text: string) => {
  const found = translateCalls.find((candidate) => candidate.text === text);
  if (!found) throw new Error(`no se pidió la traducción de "${text}"`);
  return found;
};

async function respond(text: string, translation: string | null) {
  await act(async () => call(text).answer(translation));
}

const languageSelect = () => screen.getByRole("combobox", { name: "Idioma" }) as HTMLSelectElement;
const paragraph = (text: string) => screen.getByText(text, { selector: "p" });

beforeEach(() => {
  translateCalls = [];
  FakeEventSource.instances = [];
  FakeEventSource.initial = systemStatus("INDEXING");
  localStorage.clear();
  vi.stubGlobal("fetch", vi.fn(fakeFetch));
  vi.stubGlobal("EventSource", FakeEventSource);
  vi.stubGlobal("scrollTo", vi.fn());
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("traducción en la ficha", () => {
  it("por defecto muestra el catálogo y no pide traducciones", async () => {
    renderMoviePage();
    await screen.findByText(PLOT);
    await screen.findByText(REVIEW_A);

    expect(languageSelect().value).toBe("original");
    expect(screen.getByRole("button", { name: "Ver en español" })).toBeTruthy();
    expect(screen.queryByText(/Traducido/)).toBeNull();
    expect(translateCalls).toHaveLength(0);
  });

  it("el toggle traduce sinopsis y reseñas, y cada una aparece apenas llega", async () => {
    renderMoviePage();
    await screen.findByText(REVIEW_B);

    fireEvent.click(await screen.findByRole("button", { name: "Ver en español" }));
    await vi.waitFor(() => expect(translateCalls).toHaveLength(3));
    expect(translateCalls.map(({ text, lang }) => [text, lang])).toEqual([
      [PLOT, "es"],
      [REVIEW_A, "es"],
      [REVIEW_B, "es"],
    ]);
    // Mientras tanto se sigue leyendo el original.
    expect(paragraph(PLOT)).toBeTruthy();
    expect(screen.getAllByText("Traduciendo al español…")).toHaveLength(3);

    await respond(PLOT, "Un joven mago descubre su destino.");
    const plot = await screen.findByText("Un joven mago descubre su destino.");
    expect(plot.getAttribute("lang")).toBe("es");
    expect(screen.getAllByText("Traducido al español por IA")).toHaveLength(1);
    // Las reseñas todavía no llegaron.
    expect(paragraph(REVIEW_A)).toBeTruthy();
    expect(screen.getAllByText("Traduciendo al español…")).toHaveLength(2);

    await respond(REVIEW_B, "Demasiado larga para mi gusto.");
    await respond(REVIEW_A, "Me encantó cada minuto.");
    await screen.findByText("Me encantó cada minuto.");
    expect(screen.getAllByText("Traducido al español por IA")).toHaveLength(3);
    expect(screen.queryByText("Traduciendo al español…")).toBeNull();
  });

  it("«Ver original» vuelve al catálogo sin pedir nada más", async () => {
    renderMoviePage();
    await screen.findByText(REVIEW_A);
    fireEvent.click(await screen.findByRole("button", { name: "Ver en español" }));
    await vi.waitFor(() => expect(translateCalls).toHaveLength(3));
    await respond(PLOT, "Un joven mago descubre su destino.");
    await respond(REVIEW_A, "Me encantó cada minuto.");
    await respond(REVIEW_B, "Demasiado larga para mi gusto.");
    await screen.findByText("Me encantó cada minuto.");

    fireEvent.click(screen.getByRole("button", { name: "Ver original" }));
    expect(paragraph(PLOT)).toBeTruthy();
    expect(paragraph(REVIEW_A)).toBeTruthy();
    expect(screen.queryByText(/Traducido/)).toBeNull();

    // Volver a traducir sale de la caché de la sesión: aparece sin otro pedido.
    fireEvent.click(screen.getByRole("button", { name: "Ver en español" }));
    expect(screen.getByText("Un joven mago descubre su destino.")).toBeTruthy();
    expect(translateCalls).toHaveLength(3);
  });

  it("el selector global traduce la ficha, se recuerda y manda sobre el toggle", async () => {
    renderMoviePage();
    await screen.findByText(REVIEW_A);

    fireEvent.change(languageSelect(), { target: { value: "pt" } });
    expect(localStorage.getItem("dcicflix.language")).toBe("pt");
    await vi.waitFor(() => expect(translateCalls).toHaveLength(3));
    expect(new Set(translateCalls.map(({ lang }) => lang))).toEqual(new Set(["pt"]));
    expect(screen.getAllByText("Traduciendo al portugués…")).toHaveLength(3);

    fireEvent.click(screen.getByRole("button", { name: "Ver original" }));
    expect(screen.getByRole("button", { name: "Ver en portugués" })).toBeTruthy();
    expect(screen.queryByText(/Traduciendo/)).toBeNull();

    fireEvent.change(languageSelect(), { target: { value: "de" } });
    await vi.waitFor(() =>
      expect(translateCalls.filter(({ lang }) => lang === "de")).toHaveLength(3),
    );
    expect(screen.getAllByText("Traduciendo al alemán…")).toHaveLength(3);
  });

  it("al abrir la app usa el idioma elegido en una visita anterior", async () => {
    localStorage.setItem("dcicflix.language", "fr");
    renderMoviePage();

    await vi.waitFor(() => expect(translateCalls).toHaveLength(3));
    expect(languageSelect().value).toBe("fr");
    expect(new Set(translateCalls.map(({ lang }) => lang))).toEqual(new Set(["fr"]));
  });

  it("sin traducción válida o con error se ve el original con su aviso y se puede reintentar", async () => {
    renderMoviePage();
    await screen.findByText(REVIEW_A);
    fireEvent.click(await screen.findByRole("button", { name: "Ver en español" }));
    await vi.waitFor(() => expect(translateCalls).toHaveLength(3));

    await respond(PLOT, null);
    await screen.findByText("No hubo una traducción válida: se muestra el original.");
    expect(paragraph(PLOT)).toBeTruthy();

    await act(async () =>
      call(REVIEW_A).fail(
        503,
        "ASSISTANT_UNAVAILABLE",
        "El servicio de traducción no está disponible",
      ),
    );
    const notice = await screen.findByText(/El servicio de traducción no está disponible/);
    expect(notice.textContent).toMatch(/Se muestra el original/);
    expect(paragraph(REVIEW_A)).toBeTruthy();

    const item = paragraph(REVIEW_A).closest("li")!;
    fireEvent.click(within(item).getByRole("button", { name: "Reintentar" }));
    await vi.waitFor(() =>
      expect(translateCalls.filter(({ text }) => text === REVIEW_A)).toHaveLength(2),
    );
    await act(async () => translateCalls.at(-1)!.answer("Me encantó cada minuto."));
    expect(await within(item).findByText("Me encantó cada minuto.")).toBeTruthy();
  });

  it("un corte por tiempo se reintenta solo una vez", async () => {
    renderMoviePage();
    await screen.findByText(REVIEW_A);
    fireEvent.click(await screen.findByRole("button", { name: "Ver en español" }));
    await vi.waitFor(() => expect(translateCalls).toHaveLength(3));

    await act(async () =>
      call(PLOT).fail(
        504,
        "TRANSLATION_TIMEOUT",
        "La traducción tardó demasiado, intentá de nuevo",
      ),
    );
    await vi.waitFor(
      () => expect(translateCalls.filter(({ text }) => text === PLOT)).toHaveLength(2),
      { timeout: 3000 },
    );
    await act(async () => translateCalls.at(-1)!.answer("Un joven mago descubre su destino."));
    expect(await screen.findByText("Un joven mago descubre su destino.")).toBeTruthy();
  });
});

describe("traducción bloqueada por fase", () => {
  it("en CURATING el selector y el toggle quedan deshabilitados y no se pide nada", async () => {
    FakeEventSource.initial = systemStatus("CURATING");
    localStorage.setItem("dcicflix.language", "es");
    renderMoviePage();
    await screen.findByText(REVIEW_A);
    await screen.findByText("La traducción se habilita cuando termina la curación.");

    expect(languageSelect().disabled).toBe(true);
    const toggle = screen.getByRole("button", { name: "Ver en español" }) as HTMLButtonElement;
    expect(toggle.disabled).toBe(true);
    expect(paragraph(PLOT)).toBeTruthy();
    expect(translateCalls).toHaveLength(0);
  });

  it("al terminar la curación se habilita sola, sin recargar", async () => {
    FakeEventSource.initial = systemStatus("CURATING");
    renderMoviePage();
    await screen.findByText("La traducción se habilita cuando termina la curación.");

    await act(async () =>
      FakeEventSource.instances.forEach((source) => source.emit(systemStatus("INDEXING"))),
    );
    const toggle = (await screen.findByRole("button", {
      name: "Ver en español",
    })) as HTMLButtonElement;
    await vi.waitFor(() => expect(toggle.disabled).toBe(false));
    expect(languageSelect().disabled).toBe(false);
    expect(screen.queryByText("La traducción se habilita cuando termina la curación.")).toBeNull();

    fireEvent.click(toggle);
    await vi.waitFor(() => expect(translateCalls.length).toBeGreaterThan(0));
  });
});
