/**
 * Resumen de hitos de tesis para Inicio: misma lectura que la ficha
 * (`/api/companies/<ticker>/thesis-watch`), resumida a lo accionable.
 * Inicio no leía hitos en absoluto y la ficha los escondía en Cambios:
 * un cambio pendiente solo se veía entrando empresa a empresa.
 *
 * Fuente única del «pendiente»: el `pending_change` del backend. Inicio
 * lo re-derivaba de los eventos (`events.some(e => !e.decision)`) y la
 * ficha lo matizaba por su cuenta, así que la misma tesis salía «cambio
 * pendiente de decidir» en Inicio y «pendiente de revisión» (o sin
 * distintivo) en su ficha. La clasificación vive aquí y la usan ambos.
 */
export type ThesisWatchEvent = {
  decision?: string | null;
  reading?: string | null;
  quote?: string | null;
  state_before?: string | null;
  state_after?: string | null;
};

export type ThesisWatchTimeline = {
  enabled?: boolean;
  thesis_version?: number | null;
  pending_change?: boolean;
  items?: { label?: string; state?: string; needs_review?: boolean }[];
  events?: ThesisWatchEvent[];
};

/**
 * Qué clase de pendiente declara el backend, si declara alguno:
 * - `change`: hay un evento sin decidir con cita acreditada y cambio de
 *   estado real; toca decidir mantener/actualizar/descartar.
 * - `review`: pendiente sin evento acreditado (lectura sin verificar o
 *   sin cambio de estado); no se anuncia como cambio por decidir.
 * Sin `pending_change` no hay pendiente, digan lo que digan los eventos
 * sueltos: el conteo lo manda el backend, no cada bloque.
 */
export type ThesisWatchPendingKind = 'change' | 'review' | null;

export function thesisWatchPendingKind(
  timeline: ThesisWatchTimeline | null | undefined,
): ThesisWatchPendingKind {
  if (!timeline || timeline.pending_change !== true) return null;
  const events = Array.isArray(timeline.events) ? timeline.events : [];
  const verifiedChange = events.some((event) => !event.decision
    && !event.reading
    && typeof event.quote === 'string' && event.quote.trim() !== ''
    && event.state_before !== event.state_after);
  return verifiedChange ? 'change' : 'review';
}

export type ThesisWatchSummary = {
  ticker: string;
  version: number;
  itemCount: number;
  pending: boolean;
  pendingKind: ThesisWatchPendingKind;
  firstLabel: string | null;
};

/** Solo tesis con hitos declarados o cambio pendiente; el resto no pinta. */
export function summarizeThesisWatch(
  ticker: string,
  timeline: ThesisWatchTimeline | null | undefined,
): ThesisWatchSummary | null {
  if (!timeline || typeof timeline.thesis_version !== 'number') return null;
  const items = Array.isArray(timeline.items) ? timeline.items : [];
  // Misma puerta que la ficha: seguimiento apagado y sin hitos no pinta
  // en Inicio una fila cuyo enlace lleva a un panel que no existe.
  if (timeline.enabled === false && items.length === 0) return null;
  const pendingKind = thesisWatchPendingKind(timeline);
  const pending = pendingKind !== null;
  if (items.length === 0 && !pending) return null;
  const first = items.find((item) => item.needs_review) ?? items[0];
  return {
    ticker,
    version: timeline.thesis_version,
    itemCount: items.length,
    pending,
    pendingKind,
    firstLabel: typeof first?.label === 'string' && first.label.trim() ? first.label.trim() : null,
  };
}

/** Pendientes primero; dentro de cada grupo, orden alfabético estable. */
export function sortThesisWatchSummaries(rows: ThesisWatchSummary[]): ThesisWatchSummary[] {
  return [...rows].sort((a, b) => Number(b.pending) - Number(a.pending) || a.ticker.localeCompare(b.ticker));
}

/**
 * Qué tesis revisa Inicio y cuántas hay en total. El tope de lecturas
 * por visita es de Inicio, no del dato: sin declarar el alcance, el
 * bloque enseñaba como mucho `max` filas mientras «Primeros pasos»
 * contaba todas las tesis guardadas y el conteo parecía contradecirse.
 * Duplicados por caja/espacios cuentan una vez, como en la ficha.
 */
export function selectThesisWatchTickers(
  tickers: readonly string[] | null | undefined,
  max: number,
): { selected: string[]; total: number; truncated: boolean } {
  const seen = new Set<string>();
  const unique: string[] = [];
  for (const raw of tickers ?? []) {
    const ticker = typeof raw === 'string' ? raw.trim().toUpperCase() : '';
    if (!ticker || seen.has(ticker)) continue;
    seen.add(ticker);
    unique.push(ticker);
  }
  const selected = unique.slice(0, Math.max(0, max));
  return { selected, total: unique.length, truncated: unique.length > selected.length };
}
