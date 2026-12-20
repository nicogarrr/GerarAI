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

type PriceEvidence = { date: string | null; timestamp: number | null; effectiveDate: string | null };

export type ScreenerFreshness = {
  /** Evidence in input row order, assessed at the same instant as the summary. */
  observations: PriceEvidence[];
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

/** One validity rule for the Screener header and each row. A daily candle's
 * opening timestamp can be shown as such but never supplies its session date. */
function screenerPriceEvidence(row: ScreenerFreshnessRow, nowMs: number): PriceEvidence {
  const todayEt = sessionDateEt(nowMs / 1000);
  const rawDate = row.priceDate;
  const calendar = rawDate && DATE_RE.test(rawDate) ? new Date(`${rawDate}T12:00:00Z`) : null;
  const weekday = calendar?.getUTCDay() ?? 0;
  const date = rawDate && rawDate <= todayEt && weekday >= 1 && weekday <= 5
    && calendar?.toJSON()?.slice(0, 10) === rawDate ? rawDate : null;
  const stamp = row.priceAsOf;
  const timestamp = typeof stamp === 'number' && Number.isFinite(stamp) && stamp > 0
    && stamp * 1000 <= nowMs && Number.isFinite(new Date(stamp * 1000).getTime()) ? stamp : null;
  let effectiveDate = date;
  if (!effectiveDate && row.priceTimestampKind === 'quote' && timestamp !== null) {
    const quoteDay = sessionDateEt(timestamp);
    const quoteWeekday = new Date(`${quoteDay}T12:00:00Z`).getUTCDay();
    if (quoteWeekday >= 1 && quoteWeekday <= 5) effectiveDate = quoteDay;
  }
  return { date, timestamp, effectiveDate };
}

/** Fecha de sesión efectiva de una fila, o null si no consta / es futura. */
export function effectivePriceDate(row: ScreenerFreshnessRow, nowMs: number = Date.now()): string | null {
  return screenerPriceEvidence(row, nowMs).effectiveDate;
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
  const observations = rows.map((row) => screenerPriceEvidence(row, nowMs));
  const dates = observations.map((evidence) => evidence.effectiveDate);
  const datedDates = dates.filter((date): date is string => date !== null).sort();
  const fresh = datedDates.filter((date) => isLatestSessionClose(date, nowMs)).length;
  const modalDate = mode(dates);
  const modalSource = mode(rows.map((row) => row.sourceLabel));
  return {
    observations,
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
  /** Dato más viejo declarado entre todas las filas (YYYY-MM-DD). Solo
   * cuenta filas que declaran oldest_data_at; nunca se rellena con la
   * fecha reciente, para no mostrar un rango de un día falso. */
  oldest: string | null;
  /** Dato más reciente declarado entre todas las filas (YYYY-MM-DD). */
  latest: string | null;
  /** Filas sin fecha válida: ninguna declarada, imposible o par invertido. */
  undated: number;
  /** Filas con fecha reciente pero sin la del dato más viejo. */
  partial: number;
  /** Filas con fecha del dato más viejo pero sin la reciente. */
  missingLatest: number;
};

const dayOf = (value: string | null | undefined): string | null => {
  if (!value) return null;
  const day = value.slice(0, 10);
  if (!DATE_RE.test(day)) return null;
  // Fecha de calendario real, misma regla que la evidencia de precio de
  // arriba: «2026-11-31» o «2026-02-30» cumplen el formato pero no
  // existen; declararlas en el rango de la cabecera (con undated = 0)
  // presentaba como fechado un dato roto. Sin exigir día laborable: un
  // cierre fiscal puede caer en fin de semana.
  const calendar = new Date(`${day}T12:00:00Z`);
  return calendar.toJSON()?.slice(0, 10) === day ? day : null;
};

type DatedScreenRow = { latest_data_at?: string | null; oldest_data_at?: string | null };

/** Evidence shared by the range, visible rows, and exports. */
export function screenDataDates(row: DatedScreenRow): { latest: string | null; oldest: string | null } {
  const latest = dayOf(row.latest_data_at);
  const oldest = dayOf(row.oldest_data_at);
  // An inverted pair cannot identify which endpoint is wrong.
  return latest && oldest && oldest > latest ? { latest: null, oldest: null } : { latest, oldest };
}

export function summarizeScreenDataDates(
  rows: readonly DatedScreenRow[],
): ScreenDataDates {
  let oldest: string | null = null;
  let latest: string | null = null;
  let undated = 0;
  let partial = 0;
  let missingLatest = 0;
  for (const row of rows) {
    const { latest: rowLatest, oldest: rowOldest } = screenDataDates(row);
    if (!rowLatest && !rowOldest) {
      undated += 1;
      continue;
    }
    if (rowLatest && !rowOldest) partial += 1;
    if (rowOldest && !rowLatest) missingLatest += 1;
    if (rowOldest && (!oldest || rowOldest < oldest)) oldest = rowOldest;
    if (rowLatest && (!latest || rowLatest > latest)) latest = rowLatest;
  }
  return { total: rows.length, oldest, latest, undated, partial, missingLatest };
}
