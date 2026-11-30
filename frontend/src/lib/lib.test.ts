import { describe, expect, it } from "vitest";
import { queryString } from "../api/http";
import type { AuditRun, SystemStatus } from "../api/types";
import { formatPercent, formatSeconds, ruleRows, runSeconds } from "./audit";
import { initialStatusState, statusReducer } from "../state/statusReducer";
import { formatDate, formatRuntime, userInitials } from "./format";
import { pollInterval, rejectionMessage, TEXT_MAX, voteProblem } from "./vote";
import { pageWindow } from "./pageWindow";
import { posterHue } from "./posterHue";

function status(phase: SystemStatus["phase"]): SystemStatus {
  return {
    phase,
    message: "",
    curation: { status: "done", step: null, progress: null },
    recommender: { status: "ready" },
    features: {
      browse: true,
      recommendations: true,
      interactions: true,
      translation: true,
      chat: true,
    },
  };
}

describe("pageWindow", () => {
  it("muestra todo cuando son pocas páginas", () => {
    expect(pageWindow(2, 3)).toEqual([1, 2, 3]);
  });

  it("deja huecos entre la primera, la actual y la última", () => {
    expect(pageWindow(10, 50)).toEqual([1, "gap", 9, 10, 11, "gap", 50]);
  });

  it("no deja hueco si la actual está pegada a un extremo", () => {
    expect(pageWindow(1, 50)).toEqual([1, 2, "gap", 50]);
    expect(pageWindow(50, 50)).toEqual([1, "gap", 49, 50]);
    expect(pageWindow(3, 5)).toEqual([1, 2, 3, 4, 5]);
  });

  it("con una sola página muestra solo esa", () => {
    expect(pageWindow(1, 1)).toEqual([1]);
  });
});

describe("posterHue", () => {
  it("es estable y está en el rango de un tono", () => {
    expect(posterHue("Heat")).toBe(posterHue("Heat"));
    expect(posterHue("Alien")).not.toBe(posterHue("Heat"));
    for (const title of ["", "Heat", "Amélie", "東京物語"]) {
      expect(posterHue(title)).toBeGreaterThanOrEqual(0);
      expect(posterHue(title)).toBeLessThan(360);
    }
  });
});

describe("queryString", () => {
  it("omite los valores vacíos y codifica el resto", () => {
    expect(queryString({ q: "the matrix", genre: "", page: 2, sort: undefined })).toBe(
      "?q=the+matrix&page=2",
    );
    expect(queryString({ q: "" })).toBe("");
  });
});

describe("statusReducer", () => {
  const first = statusReducer(initialStatusState, {
    type: "status",
    status: status("CURATING"),
    at: 1,
  });

  it("la primera lectura no cuenta como desbloqueo, aunque ya esté READY", () => {
    const state = statusReducer(initialStatusState, {
      type: "status",
      status: status("READY"),
      at: 1,
    });
    expect(state.unlockedAt).toBeNull();
  });

  it("pasar de otra fase a READY marca el desbloqueo", () => {
    const state = statusReducer(first, { type: "status", status: status("READY"), at: 99 });
    expect(state.unlockedAt).toBe(99);
  });

  it("volver a recibir READY no reinicia el desbloqueo", () => {
    const ready = statusReducer(first, { type: "status", status: status("READY"), at: 99 });
    expect(
      statusReducer(ready, { type: "status", status: status("READY"), at: 200 }).unlockedAt,
    ).toBe(99);
  });

  it("un estado nuevo borra la marca de inalcanzable", () => {
    const lost = statusReducer(initialStatusState, { type: "unreachable" });
    expect(lost.unreachable).toBe(true);
    expect(
      statusReducer(lost, { type: "status", status: status("CURATING"), at: 1 }).unreachable,
    ).toBe(false);
  });
});

describe("formatos", () => {
  it("escribe la duración en horas y minutos", () => {
    expect(formatRuntime(45)).toBe("45 min");
    expect(formatRuntime(120)).toBe("2 h");
    expect(formatRuntime(136)).toBe("2 h 16 min");
  });

  it("no corre las fechas de calendario según la zona horaria", () => {
    expect(formatDate("1999-03-31T00:00:00Z")).toBe("31 de marzo de 1999");
  });

  it("avisa cuando no hay fecha", () => {
    expect(formatDate(null)).toBe("Sin fecha");
  });

  it("extrae iniciales del nombre de usuario", () => {
    expect(userInitials("Leo Roberts")).toBe("LR");
    expect(userInitials("Ana Maria Perez")).toBe("AP");
    expect(userInitials("Madonna")).toBe("MA");
    expect(userInitials("   ")).toBe("?");
  });
});

describe("voto", () => {
  const text = "Una gran película, la recomiendo.";

  it("pide puntaje y un texto de 10 a 2000 caracteres", () => {
    expect(voteProblem(null, text)).toMatch(/puntaje/);
    expect(voteProblem(4, "corto")).toMatch(/al menos 10/);
    expect(voteProblem(4, "          x          ")).toMatch(/al menos 10/);
    expect(voteProblem(4, "x".repeat(TEXT_MAX + 1))).toMatch(/superar/);
    expect(voteProblem(4, text)).toBeNull();
    expect(voteProblem(1, "x".repeat(10))).toBeNull();
    expect(voteProblem(5, "x".repeat(TEXT_MAX))).toBeNull();
  });

  it("consulta seguido al principio, después más espaciado y deja de hacerlo con resultado", () => {
    expect(pollInterval(undefined, 0)).toBe(1000);
    expect(pollInterval("pending", 14)).toBe(1000);
    expect(pollInterval("pending", 15)).toBe(5000);
    expect(pollInterval("persisted", 1)).toBe(false);
    expect(pollInterval("rejected", 1)).toBe(false);
  });

  it("explica los rechazos y tiene un mensaje general", () => {
    expect(rejectionMessage("UNKNOWN_MOVIE")).toMatch(/catálogo/);
    expect(rejectionMessage("UNKNOWN_USER")).toMatch(/usuario/);
    expect(rejectionMessage(null)).toBe("No pudimos publicar tu reseña.");
  });
});

describe("auditoría", () => {
  const run: AuditRun = {
    run_id: "cur-20261120-180000",
    rules_version: 2,
    status: "done",
    started_at: "2026-11-20T18:00:00Z",
    finished_at: "2026-11-20T18:25:30Z",
    durations: {},
    diagnosis: { R07: 25, M01: 417, L01: 928, UNCLASSIFIED: 0 },
    corrections: { M01: { updated: 417 }, R07: { flagged: 25 }, L01: { imputed: 920, flagged: 8 } },
    postconditions: {
      detectors: { M01: 0, R07: 25, L01: 8 },
      movies: 2,
      reviews: 3,
      unclassified: 0,
      orphan_reviews: 0,
      duplicate_votes: 0,
    },
    imputation: null,
    calibration: null,
    error: null,
  };

  it("ordena las reglas de películas, reseñas, LLM y sin clasificar", () => {
    expect(ruleRows(run).map((row) => row.rule)).toEqual(["M01", "R07", "L01", "UNCLASSIFIED"]);
  });

  it("separa las corregidas de las marcadas y toma el después de los detectores", () => {
    const l01 = ruleRows(run).find((row) => row.rule === "L01")!;
    expect([l01.before, l01.fixed, l01.flagged, l01.after]).toEqual([928, 920, 8, 8]);
    const r07 = ruleRows(run).find((row) => row.rule === "R07")!;
    expect([r07.fixed, r07.flagged, r07.entity]).toEqual([0, 25, "review"]);
  });

  it("cuenta las detectadas que otra regla eliminó antes, sin restar en L01", () => {
    const withDeletions: AuditRun = {
      ...run,
      diagnosis: { ...run.diagnosis, R02: 2330 },
      corrections: { ...run.corrections, R02: { remapped: 2307 }, L01: { imputed: 2130 } },
    };
    const rows = ruleRows(withDeletions);
    const removed = (rule: string) => rows.find((row) => row.rule === rule)!.removedEarlier;
    expect([removed("R02"), removed("L01"), removed("M01"), removed("R07")]).toEqual([23, 0, 0, 0]);
  });

  it("formatea duraciones y porcentajes", () => {
    expect(runSeconds(run)).toBe(1530);
    expect(formatSeconds(1530)).toBe("25 min 30 s");
    expect(formatSeconds(1.5)).toBe("1,5 s");
    expect(runSeconds({ ...run, finished_at: null })).toBeNull();
    expect(formatPercent(0.857)).toBe("86 %");
    expect(formatPercent(null)).toBe("—");
  });
});
