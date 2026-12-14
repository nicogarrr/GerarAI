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
  /** Cuántas alertas de cada severidad hay en el grupo: la cabecera dice
   *  «Crítica ×1» en vez de etiquetar todo el grupo como crítico cuando
   *  solo una lo es (743 reglas, todo «crítica», auditoría 2026-12-14). */
  severityCounts: Record<string, number>;
  items: T[];
};

const SEVERITY_RANK: Record<string, number> = {
  critical: 0, high: 1, medium: 2, low: 3, info: 4,
};

export function severityRank(severity: string): number {
  return SEVERITY_RANK[severity] ?? 2;
}

export type TriggeredDedupable = TriggeredGroupable & {
  title: string;
  sourceUrl: string | null;
  eventForm: string | null;
  eventDate: string | null;
};

/**
 * Pliega las entregas duplicadas de un mismo hecho: la misma alerta
 * repetida en la respuesta (mismo id) o el mismo documento disparado por
 * dos reglas (mismo ticker, tipo, titular y URL fuente). Sin URL fuente no
 * se fusiona nada por parecido: dos avisos de precio distintos del mismo
 * valor no son un duplicado. Se conserva la primera, que es la que el
 * motor ordena antes.
 */
export function dedupeTriggeredAlerts<T extends TriggeredDedupable>(alerts: T[]): T[] {
  const seen = new Set<string>();
  const result: T[] = [];
  for (const item of alerts) {
    const keys = [`id:${item.id}`];
    if (item.sourceUrl) {
      keys.push([
        'event',
        item.ticker?.trim().toUpperCase() ?? '',
        item.alert_type,
        item.eventForm ?? '',
        item.eventDate ?? '',
        item.sourceUrl,
      ].join('|'));
    }
    if (keys.some((key) => seen.has(key))) continue;
    for (const key of keys) seen.add(key);
    result.push(item);
  }
  return result;
}

/**
 * La alerta que encabeza «Qué ha cambiado»: la disparada más reciente de
 * las últimas 24 h o, si no hay ninguna en ese plazo, la última conocida.
 * Un aviso con reloj adelantado no cuenta como disparado; sin
 * triggeredAt no se afirma la hora del suceso ni entra en el recuento.
 * Inicio usa esta misma elección para no repetir esa alerta en la tarjeta
 * de Alertas de abajo.
 */
export function pickTodayTriggeredAlert<T extends TriggeredGroupable>(
  alerts: T[],
  nowMs: number,
): { item: T | null; recentCount: number } {
  const eligible = alerts.filter(({ triggeredAt }) => {
    const at = Date.parse(triggeredAt ?? '');
    return !Number.isFinite(at) || at <= nowMs;
  });
  const recent = eligible.filter(({ triggeredAt }) =>
    Date.parse(triggeredAt ?? '') >= nowMs - 24 * 60 * 60 * 1000);
  return {
    item: recent[0] ?? eligible[0] ?? null,
    recentCount: new Set(recent.map((entry) => entry.id)).size,
  };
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
        severity: item.severity, severityCounts: {}, items: [],
      };
      groups.set(key, group);
    }
    if (severityRank(item.severity) < severityRank(group.severity)) {
      group.severity = item.severity;
    }
    group.severityCounts[item.severity] = (group.severityCounts[item.severity] ?? 0) + 1;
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
