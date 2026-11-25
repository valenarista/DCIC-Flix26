import { getJson } from "./http";
import type { SystemStatus } from "./types";

export function fetchStatus(signal?: AbortSignal): Promise<SystemStatus> {
  return getJson("/api/status", signal);
}
