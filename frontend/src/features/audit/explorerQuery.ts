import { useSearchParams } from "react-router";
import type { AuditEventQuery } from "../../api/audit";

export const EXPLORER_ID = "explorador";

/** Los filtros del explorador viven en la URL, como los del catálogo: un evento se puede
 * compartir con un enlace. */
export function useExplorerQuery() {
  const [params, setParams] = useSearchParams();
  const query: AuditEventQuery = {
    rule: params.get("rule") ?? "",
    entity: params.get("entity") ?? "",
    action: params.get("action") ?? "",
    q: params.get("q") ?? "",
    page: Math.max(1, Number(params.get("page")) || 1),
  };

  const update = (changes: Partial<AuditEventQuery>) => {
    const next = new URLSearchParams(params);
    if (!("page" in changes)) next.delete("page");
    for (const [key, value] of Object.entries(changes)) {
      if (value === "" || (key === "page" && value === 1)) next.delete(key);
      else next.set(key, String(value));
    }
    setParams(next, { preventScrollReset: true });
  };

  const showRule = (rule: string) => {
    setParams({ rule }, { preventScrollReset: true });
    // El foco también va al explorador: si no, con teclado hay que recorrer el resto de
    // las tarjetas para llegar a los eventos.
    const heading = document.getElementById(EXPLORER_ID);
    heading?.scrollIntoView();
    heading?.focus({ preventScroll: true });
  };

  return { query, update, showRule };
}
