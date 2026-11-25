import { useAuditSummary } from "../api/audit";
import { ApiError } from "../api/http";
import type { AuditRun } from "../api/types";
import { QueryError } from "../components/QueryError";
import { Skeleton } from "../components/Skeleton";
import { CurationProgress } from "../features/audit/CurationProgress";
import { EventExplorer } from "../features/audit/EventExplorer";
import { useExplorerQuery } from "../features/audit/explorerQuery";
import { LlmPanel } from "../features/audit/LlmPanel";
import { RulesBoard } from "../features/audit/RulesBoard";
import { RunOverview } from "../features/audit/RunOverview";
import { ruleRows } from "../lib/audit";
import { useSystemStatus } from "../state/status";

/** Auditoría de la curación (PLAN.md §6.4). Sin enlace en la navegación y fuera de los
 * buscadores: es para la cátedra, no para el público. */
export function AuditPage() {
  const { status } = useSystemStatus();
  const { data: run, error, isPending, refetch } = useAuditSummary();
  const { showRule } = useExplorerQuery();
  const notReady = error instanceof ApiError && error.code === "AUDIT_NOT_READY";

  return (
    <>
      <title>Auditoría | DCIC-Flix26</title>
      <meta name="robots" content="noindex, nofollow" />
      <h1 className="display text-5xl sm:text-7xl">Auditoría</h1>
      <p className="mt-3 max-w-prose text-fog">
        Qué encontró el agente de curación en el dataset crudo, qué corrigió y cómo le fue al LLM al
        imputar los ratings que faltaban.
      </p>

      {status?.phase === "CURATING" && (
        <CurationProgress curation={status.curation} showsPrevious={run !== undefined} />
      )}

      {notReady ? (
        <p className="mt-8 text-fog">
          La primera curación todavía no terminó. La auditoría aparece acá apenas se publique el
          catálogo limpio.
        </p>
      ) : error ? (
        <div className="mt-8">
          <QueryError error={error} onRetry={() => void refetch()} />
        </div>
      ) : isPending ? (
        <div className="mt-8 space-y-4" aria-busy="true">
          <Skeleton className="h-24" />
          <Skeleton className="h-64" />
        </div>
      ) : (
        <AuditReport run={run} onSelectRule={showRule} />
      )}
    </>
  );
}

function AuditReport({
  run,
  onSelectRule,
}: {
  run: AuditRun;
  onSelectRule: (rule: string) => void;
}) {
  const rows = ruleRows(run);

  return (
    <>
      <RunOverview run={run} />
      <RulesBoard rows={rows} onSelect={onSelectRule} />
      <LlmPanel run={run} />
      <EventExplorer rows={rows} />
    </>
  );
}
