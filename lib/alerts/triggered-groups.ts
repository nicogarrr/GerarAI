/**
 * Alertas disparadas agrupadas por importancia y contexto (P6).
 *
 * Contexto = ticker cuando la alerta es de una empresa; si no, su tipo
 * (resumen diario, cartera…). Los grupos se ordenan por la severidad más
 * alta que contienen y, a igualdad, por el disparo más reciente; dentro
 * del grupo se conserva el orden del motor (estado, severidad, fecha).
 * Nada se descarta ni se fusiona: agrupar solo ordena la lectura.
 */
export type TriggeredGroupable = {
  id: number;
  severity: string;
  alert_type: string;
  ticker: string | null;
  triggeredAt: string | null;
  createdAt: string;
};

export type TriggeredGroup<T extends TriggeredGroupable> = {
  key: string;
  /** Ticker del contexto, o null para grupos por tipo. */
  ticker: string | null;
  alertType: string;
  /** Severidad más alta del grupo: critical | high | medium | low. */
  severity: string;
  items: T[];
};

const SEVERITY_RANK: Record<string, number> = {
  critical: 0, high: 1, medium: 2, low: 3,
};

export function severityRank(severity: string): number {
  return SEVERITY_RANK[severity] ?? 2;
}

export function groupTriggeredAlerts<T extends TriggeredGroupable>(
  alerts: T[],
): TriggeredGroup<T>[] {
  const groups = new Map<string, TriggeredGroup<T>>();
  for (const item of alerts) {
    const ticker = item.ticker?.trim().toUpperCase() || null;
    const key = ticker ? `ticker:${ticker}` : `type:${item.alert_type}`;
    let group = groups.get(key);
    if (!group) {
      group = {
        key, ticker, alertType: item.alert_type,
        severity: item.severity, items: [],
      };
      groups.set(key, group);
    }
    if (severityRank(item.severity) < severityRank(group.severity)) {
      group.severity = item.severity;
    }
    group.items.push(item);
  }
  const latest = (group: TriggeredGroup<T>) => Math.max(
    ...group.items.map((item) => Date.parse(item.triggeredAt ?? item.createdAt) || 0),
  );
  return [...groups.values()].sort((a, b) =>
    severityRank(a.severity) - severityRank(b.severity)
    || latest(b) - latest(a)
    || a.key.localeCompare(b.key));
}
