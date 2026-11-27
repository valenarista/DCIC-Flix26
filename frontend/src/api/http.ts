export class ApiError extends Error {
  readonly status: number;
  readonly code: string;

  constructor(status: number, code: string, message: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

type Param = string | number | undefined;

export function queryString(params: Record<string, Param>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== "") search.set(key, String(value));
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

export function getJson<T>(path: string, signal?: AbortSignal): Promise<T> {
  return request(path, { signal, headers: { Accept: "application/json" } });
}

export function postJson<T>(path: string, body: unknown, signal?: AbortSignal): Promise<T> {
  return request(path, {
    method: "POST",
    signal,
    headers: { Accept: "application/json", "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

/** Errores del gateway: `{"error": {"code": "...", "message": "..."}}`. */
async function request<T>(path: string, init: RequestInit): Promise<T> {
  const response = await fetch(path, init);
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new ApiError(
      response.status,
      body?.error?.code ?? "HTTP_ERROR",
      body?.error?.message ??
        (response.status >= 500
          ? "El servidor no está disponible por ahora. Probá de nuevo en unos segundos."
          : "No pudimos completar la solicitud."),
    );
  }
  return response.json() as Promise<T>;
}
