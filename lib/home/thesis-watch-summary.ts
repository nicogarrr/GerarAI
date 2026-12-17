/**
 * Resumen de hitos de tesis para Inicio: misma lectura que la ficha
 * (`/api/companies/<ticker>/thesis-watch`), resumida a lo accionable.
 * Inicio no leía hitos en absoluto y la ficha los escondía en Cambios:
 * un cambio pendiente solo se veía entrando empresa a empresa.
 */
export type ThesisWatchTimeline = {
  thesis_version?: number | null;
  pending_change?: boolean;
  items?: { label?: string; state?: string; needs_review?: boolean }[];
  events?: { decision?: string | null }[];
};

export type ThesisWatchSummary = {
  ticker: string;
  version: number;
  itemCount: number;
  pending: boolean;
  firstLabel: string | null;
};

/** Solo tesis con hitos declarados o cambio pendiente; el resto no pinta. */
export function summarizeThesisWatch(
  ticker: string,
  timeline: ThesisWatchTimeline | null | undefined,
): ThesisWatchSummary | null {
  if (!timeline || typeof timeline.thesis_version !== 'number') return null;
  const items = Array.isArray(timeline.items) ? timeline.items : [];
  const pending = timeline.pending_change === true
    || (Array.isArray(timeline.events) && timeline.events.some((event) => !event.decision));
  if (items.length === 0 && !pending) return null;
  const first = items.find((item) => item.needs_review) ?? items[0];
  return {
    ticker,
    version: timeline.thesis_version,
    itemCount: items.length,
    pending,
    firstLabel: typeof first?.label === 'string' && first.label.trim() ? first.label.trim() : null,
  };
}

/** Pendientes primero; dentro de cada grupo, orden alfabético estable. */
export function sortThesisWatchSummaries(rows: ThesisWatchSummary[]): ThesisWatchSummary[] {
  return [...rows].sort((a, b) => Number(b.pending) - Number(a.pending) || a.ticker.localeCompare(b.ticker));
}
