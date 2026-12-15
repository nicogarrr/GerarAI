import { isLatestSessionClose, sessionDateEt } from '@/lib/market/quote-freshness';

/**
 * Frescura declarada de la tabla «Explorar» del screener.
 *
 * Antes la cabecera juzgaba la antigüedad con la fecha MÁS RECIENTE de la
 * tabla (`isLatestSessionClose(latestPriceDate)`): con 24 filas de una
 * sesión vieja y 1 de la última, la sesión común (la moda, la vieja) se
 * declaraba sin aviso de dato antiguo. Y las filas en vivo (timestamp de
 * cotización, sin `priceDate`) no contaban como fechadas: una tabla entera
 * en vivo declaraba «fuente no consta · antigüedad no consta».
 *
 * Regla honesta: la tabla solo es fresca si TODAS las filas están fechadas
 * en la última sesión exigible (o en la sesión en curso). Fecha futura
 * (posterior a hoy en Nueva York) o timestamp futuro no es frescura: es un
 * dato roto y cuenta como no fechado. La moda sigue siendo lo que declara
 * la cabecera; este resumen dice cuántas filas la respaldan.
 */

export type ScreenerFreshnessRow = {
  priceDate?: string | null;
  /** Epoch en segundos de la cotización puntual, si la fila no trae fecha. */
  priceAsOf?: number | null;
  priceTimestampKind?: string | null;
  /** Fuente ya rotulada para pintar (priceSourceLabel), si consta. */
  sourceLabel?: string | null;
};

export type ScreenerFreshness = {
  total: number;
  /** Filas con fecha de precio válida (no futura). */
  dated: number;
  /** Filas sin fecha válida: sin fecha, timestamp roto o fecha futura. */
  undated: number;
  /** Filas en la última sesión exigible o en la sesión en curso. */
  fresh: number;
  /** Filas fechadas en una sesión anterior a la última exigible. */
  older: number;
  oldestDate: string | null;
  latestDate: string | null;
  /** Sesión común (moda) que declara la cabecera y cuántas filas la tienen. */
  modalDate: string | null;
  modalDateCount: number;
  /** Fuente común (moda) y cuántas filas la tienen. */
  modalSource: string | null;
  modalSourceCount: number;
  /** True solo si todas las filas están fechadas y frescas. */
  allFresh: boolean;
  /** Hay mezcla que declarar: más de una sesión o filas sin fecha. */
  mixed: boolean;
};

const DATE_RE = /^\d{4}-\d{2}-\d{2}$/;

/** Fecha de sesión efectiva de una fila, o null si no consta / es futura. */
export function effectivePriceDate(row: ScreenerFreshnessRow, nowMs: number = Date.now()): string | null {
  const todayEt = sessionDateEt(nowMs / 1000);
  if (row.priceDate && DATE_RE.test(row.priceDate)) {
    // El universo es de EE. UU.: una «sesión» en sábado/domingo o futura es
    // un dato roto, no una sesión fresca.
    const weekday = new Date(`${row.priceDate}T12:00:00Z`).getUTCDay();
    return row.priceDate <= todayEt && weekday >= 1 && weekday <= 5 ? row.priceDate : null;
  }
  // Cotización puntual (Finnhub): su sesión es la fecha ET del timestamp.
  // Una vela diaria (daily_candle_open) sin priceDate no se fecha por su
  // apertura: sería inventar el día de mercado.
  if (
    row.priceTimestampKind === 'quote'
    && typeof row.priceAsOf === 'number'
    && Number.isFinite(row.priceAsOf)
    && row.priceAsOf > 0
    && row.priceAsOf * 1000 <= nowMs + 15 * 60 * 1000
  ) {
    const date = sessionDateEt(row.priceAsOf);
    const weekday = new Date(`${date}T12:00:00Z`).getUTCDay();
    return date <= todayEt && weekday >= 1 && weekday <= 5 ? date : null;
  }
  return null;
}

function mode(values: Array<string | null | undefined>): { value: string | null; count: number } {
  const counts = new Map<string, number>();
  for (const value of values) if (value) counts.set(value, (counts.get(value) ?? 0) + 1);
  const top = [...counts.entries()].sort((a, b) => b[1] - a[1])[0];
  return { value: top?.[0] ?? null, count: top?.[1] ?? 0 };
}

export function summarizeScreenerFreshness(
  rows: readonly ScreenerFreshnessRow[],
  nowMs: number = Date.now(),
): ScreenerFreshness {
  const dates = rows.map((row) => effectivePriceDate(row, nowMs));
  const datedDates = dates.filter((date): date is string => date !== null).sort();
  const fresh = datedDates.filter((date) => isLatestSessionClose(date, nowMs)).length;
  const modalDate = mode(dates);
  const modalSource = mode(rows.map((row) => row.sourceLabel));
  return {
    total: rows.length,
    dated: datedDates.length,
    undated: rows.length - datedDates.length,
    fresh,
    older: datedDates.length - fresh,
    oldestDate: datedDates[0] ?? null,
    latestDate: datedDates[datedDates.length - 1] ?? null,
    modalDate: modalDate.value,
    modalDateCount: modalDate.count,
    modalSource: modalSource.value,
    modalSourceCount: modalSource.count,
    allFresh: rows.length > 0 && fresh === rows.length,
    mixed: new Set(datedDates).size > 1 || (datedDates.length > 0 && datedDates.length < rows.length),
  };
}

/**
 * Rango de fechas de los datos que evalúa el motor de filtros («Mis
 * filtros»): cada fila trae el dato más reciente y el más viejo que entra
 * en sus criterios. Sin resumen, una tabla que mezcla criterios de 2020
 * con otros de este mes solo declaraba la fecha por fila, sin que se viera
 * la mezcla de un vistazo.
 */
export type ScreenDataDates = {
  total: number;
  /** Dato más viejo conocido entre todas las filas (YYYY-MM-DD). */
  oldest: string | null;
  /** Dato más reciente conocido entre todas las filas (YYYY-MM-DD). */
  latest: string | null;
  /** Filas sin ninguna fecha declarada. */
  undated: number;
  /** Filas con fecha reciente pero sin la del dato más viejo. */
  partial: number;
};

const dayOf = (value: string | null | undefined): string | null => {
  if (!value) return null;
  const day = value.slice(0, 10);
  return DATE_RE.test(day) ? day : null;
};

export function summarizeScreenDataDates(
  rows: readonly { latest_data_at?: string | null; oldest_data_at?: string | null }[],
): ScreenDataDates {
  let oldest: string | null = null;
  let latest: string | null = null;
  let undated = 0;
  let partial = 0;
  for (const row of rows) {
    const rowLatest = dayOf(row.latest_data_at);
    const rowOldest = dayOf(row.oldest_data_at);
    if (!rowLatest && !rowOldest) {
      undated += 1;
      continue;
    }
    if (rowLatest && !rowOldest) partial += 1;
    const low = rowOldest ?? rowLatest;
    const high = rowLatest ?? rowOldest;
    if (low && (!oldest || low < oldest)) oldest = low;
    if (high && (!latest || high > latest)) latest = high;
  }
  return { total: rows.length, oldest, latest, undated, partial };
}
