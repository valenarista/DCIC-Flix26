import type { ReactNode } from "react";
import type { Features, SystemStatus } from "../api/types";
import { useSystemStatus } from "../state/status";

interface FeatureGateProps {
  feature: keyof Features;
  /** Lo que se ve mientras la función está bloqueada: recibe el estado para mostrar el avance. */
  fallback: (status: SystemStatus | null) => ReactNode;
  children: ReactNode;
}

/** La interfaz solo lee los flags del gateway; la lógica de fases vive allá. */
export function FeatureGate({ feature, fallback, children }: FeatureGateProps) {
  const { status } = useSystemStatus();
  return status?.features[feature] ? children : fallback(status);
}
