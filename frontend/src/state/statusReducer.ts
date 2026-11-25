import type { SystemStatus } from "../api/types";

type Connection = "connecting" | "live" | "polling";

export interface StatusState {
  status: SystemStatus | null;
  connection: Connection;
  /** No se pudo obtener ningún estado: ni por SSE ni por sondeo. */
  unreachable: boolean;
  /** Momento en que el sistema pasó a READY estando abierta la página. */
  unlockedAt: number | null;
}

export type StatusAction =
  | { type: "status"; status: SystemStatus; at: number }
  | { type: "connection"; connection: Connection }
  | { type: "unreachable" };

export const initialStatusState: StatusState = {
  status: null,
  connection: "connecting",
  unreachable: false,
  unlockedAt: null,
};

export function statusReducer(state: StatusState, action: StatusAction): StatusState {
  switch (action.type) {
    case "status": {
      // Solo cuenta como desbloqueo ver el paso a READY; abrir la página ya con todo listo no.
      const unlocked =
        state.status !== null && state.status.phase !== "READY" && action.status.phase === "READY";
      return {
        ...state,
        status: action.status,
        unreachable: false,
        unlockedAt: unlocked ? action.at : state.unlockedAt,
      };
    }
    case "connection":
      return { ...state, connection: action.connection };
    case "unreachable":
      return { ...state, unreachable: true };
  }
}
