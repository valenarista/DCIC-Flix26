import { useQueryClient } from "@tanstack/react-query";
import { createContext, useContext, useEffect, useReducer, type ReactNode } from "react";
import { fetchStatus } from "../api/status";
import type { Phase, SystemStatus } from "../api/types";
import { initialStatusState, statusReducer, type StatusState } from "./statusReducer";

const POLL_MS = 5000;

const StatusContext = createContext<StatusState | null>(null);

/** Fase y flags del sistema en vivo (PLAN.md §9). Ningún componente reimplementa la lógica
 * de fases: lee el estado desde acá. */
export function StatusProvider({ children }: { children: ReactNode }) {
  const [state, dispatch] = useReducer(statusReducer, initialStatusState);
  const queryClient = useQueryClient();

  useEffect(() => {
    const controller = new AbortController();
    let lastPhase: Phase | undefined;
    let poller: number | undefined;

    const apply = (status: SystemStatus) => {
      // Un cambio de fase puede significar otro catálogo (crudo → limpio): se vuelve a pedir todo.
      if (lastPhase !== undefined && lastPhase !== status.phase) {
        void queryClient.invalidateQueries();
      }
      lastPhase = status.phase;
      dispatch({ type: "status", status, at: Date.now() });
    };

    const poll = () => {
      fetchStatus(controller.signal).then(apply, () => {
        if (!controller.signal.aborted) dispatch({ type: "unreachable" });
      });
    };
    const startPolling = () => {
      dispatch({ type: "connection", connection: "polling" });
      if (poller === undefined) {
        poll();
        poller = window.setInterval(poll, POLL_MS);
      }
    };
    const stopPolling = () => {
      window.clearInterval(poller);
      poller = undefined;
    };

    // EventSource reconecta solo; mientras está caído se sondea para no quedar a ciegas.
    const source = new EventSource("/api/status/stream");
    source.addEventListener("status", (event) => apply(JSON.parse(event.data)));
    source.onopen = () => {
      stopPolling();
      dispatch({ type: "connection", connection: "live" });
    };
    source.onerror = startPolling;

    return () => {
      controller.abort();
      source.close();
      stopPolling();
    };
  }, [queryClient]);

  return <StatusContext value={state}>{children}</StatusContext>;
}

export function useSystemStatus(): StatusState {
  const state = useContext(StatusContext);
  if (!state) throw new Error("useSystemStatus se usa dentro de StatusProvider");
  return state;
}
