import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { ApiError, getJson, queryString } from "./http";
import type { AuditEvent, AuditRun, Page } from "./types";

export const AUDIT_PAGE_SIZE = 20;

export interface AuditEventQuery {
  rule: string;
  entity: string;
  action: string;
  q: string;
  page: number;
}

/** Antes de la primera publicación el gateway responde 404 `AUDIT_NOT_READY`: reintentar no
 * cambia nada, la página se vuelve a pedir sola cuando cambia la fase. */
function retryUnlessNotReady(failures: number, error: Error): boolean {
  return !(error instanceof ApiError && error.status === 404) && failures < 1;
}

export function useAuditSummary() {
  return useQuery({
    queryKey: ["audit", "summary"],
    queryFn: ({ signal }) => getJson<AuditRun>("/api/audit/summary", signal),
    retry: retryUnlessNotReady,
  });
}

export function useAuditEvents(query: AuditEventQuery, enabled: boolean) {
  return useQuery({
    queryKey: ["audit", "events", query],
    enabled,
    queryFn: ({ signal }) =>
      getJson<Page<AuditEvent>>(
        `/api/audit/events${queryString({ ...query, size: AUDIT_PAGE_SIZE })}`,
        signal,
      ),
    placeholderData: keepPreviousData,
    retry: retryUnlessNotReady,
  });
}
