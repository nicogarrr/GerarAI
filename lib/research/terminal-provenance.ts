/**
 * Procedencia y frescura por métrica del Terminal financiero.
 *
 * Frente A (vs StockAnalysis/TIKR/Koyfin): cada métrica declara de dónde
 * sale cada cifra y cuándo se publicó, sin pintar marcas de proveedor
 * (decisión #5748: la categoría de la fuente sí, el branding no) y sin
 * inventar fechas: si el backend no conoce la fecha de publicación, el
 * resumen lo dice (publishedAt null) en vez de sustituirla por la de
 * ingesta o por el cierre del periodo.
 */

export type TerminalSourceCategory = 'official' | 'unofficial' | 'calculated' | 'other' | 'unknown';

export interface TerminalProvenancePoint {
  period: string;
  fiscal_year?: number | null;
  fiscal_quarter?: string | null;
  frequency?: string;
  value: string | number | null;
  status: string;
  /** Fecha de publicación del documento (filing), ISO; null si no se conoce. */
  published_at?: string | null;
  /** Fecha de cálculo para métricas calculadas, ISO; nunca se presenta como publicación. */
  computed_at?: string | null;
  source?: { type?: string | null; url?: string | null; title?: string | null } | null;
}

const OFFICIAL = new Set([
  'sec', 'sec_filing', 'sec_edgar', 'esef', 'cnmv', 'filing', 'primary_official',
  'company_ir', 'investor_relations',
]);
const UNOFFICIAL = new Set(['yahoo_fundamentals', 'yahoo_finance', 'yahoo', 'yfinance', 'yahoo_finance_intraday']);
const CALCULATED = new Set(['calculated_metric', 'financial_facts']);

/** Categoría visible de la fuente, sin marca de proveedor. */
export function terminalSourceCategory(type: string | null | undefined): TerminalSourceCategory {
  const key = (type ?? '').trim().toLowerCase();
  if (!key) return 'unknown';
  if (OFFICIAL.has(key)) return 'official';
  if (UNOFFICIAL.has(key)) return 'unofficial';
  if (CALCULATED.has(key)) return 'calculated';
  return 'other';
}

function quarterRank(point: TerminalProvenancePoint): number {
  const q = (point.fiscal_quarter ?? '').trim().toUpperCase();
  if (q === 'FY') return 5;
  const match = /^Q([1-4])$/.exec(q);
  if (match) return Number(match[1]);
  const period = point.period ?? '';
  const dated = /:(FY|Q[1-4])$/.exec(period);
  if (dated) return dated[1] === 'FY' ? 5 : Number(dated[1][1]);
  const named = /\bQ([1-4])\b/i.exec(period);
  if (named) return Number(named[1]);
  return point.frequency === 'annual' ? 5 : 0;
}

function pointYear(point: TerminalProvenancePoint): number | null {
  if (typeof point.fiscal_year === 'number' && Number.isInteger(point.fiscal_year)) return point.fiscal_year;
  const match = /(\d{4})/.exec(point.period ?? '');
  return match ? Number(match[1]) : null;
}

/** Orden cronológico ascendente estable (año, trimestre, periodo). */
export function sortTerminalSeries<T extends TerminalProvenancePoint>(series: readonly T[]): T[] {
  return [...series].sort((a, b) => {
    const yearDiff = (pointYear(a) ?? 0) - (pointYear(b) ?? 0);
    if (yearDiff !== 0) return yearDiff;
    const quarterDiff = quarterRank(a) - quarterRank(b);
    if (quarterDiff !== 0) return quarterDiff;
    return String(a.period).localeCompare(String(b.period));
  });
}

export interface TerminalMetricProvenance {
  /** Punto más reciente con valor (el que manda en frescura). */
  latest: TerminalProvenancePoint | null;
  /** Ejercicios fiscales distintos con valor, y su rango. */
  fiscalYears: number;
  firstFiscalYear: number | null;
  lastFiscalYear: number | null;
  /** Recuento de puntos con valor por categoría de fuente. */
  sourceMix: Partial<Record<TerminalSourceCategory, number>>;
  /** Publicación más reciente conocida entre los puntos; null si ninguna. */
  latestPublishedAt: string | null;
  /** Días desde la publicación más reciente; null sin fecha o si es futura. */
  publishedAgeDays: number | null;
  /**
   * Frescura honesta: 'stale' solo cuando la publicación más reciente
   * supera los 400 días (más de un ciclo anual completo sin publicar);
   * sin fecha conocida es 'unknown', nunca 'fresh' por defecto.
   */
  freshness: 'fresh' | 'stale' | 'unknown';
}

export const TERMINAL_STALE_PUBLISHED_DAYS = 400;

export function terminalMetricProvenance(
  series: readonly TerminalProvenancePoint[],
  now: Date = new Date(),
): TerminalMetricProvenance {
  const withValue = sortTerminalSeries(series.filter((point) => point.value !== null && Number.isFinite(Number(point.value))));
  const latest = withValue.length ? withValue[withValue.length - 1] : null;
  const years = [...new Set(withValue.map(pointYear).filter((y): y is number => y !== null))].sort((a, b) => a - b);
  const sourceMix: Partial<Record<TerminalSourceCategory, number>> = {};
  for (const point of withValue) {
    const category = terminalSourceCategory(point.source?.type);
    sourceMix[category] = (sourceMix[category] ?? 0) + 1;
  }
  let latestPublishedAt: string | null = null;
  let latestPublishedMs = Number.NEGATIVE_INFINITY;
  for (const point of withValue) {
    const raw = point.published_at?.trim();
    if (!raw) continue;
    const ms = Date.parse(raw);
    if (Number.isFinite(ms) && ms > latestPublishedMs) {
      latestPublishedMs = ms;
      latestPublishedAt = raw;
    }
  }
  const ageDays = latestPublishedAt === null
    ? null
    : Math.floor((now.getTime() - latestPublishedMs) / 86_400_000);
  const publishedAgeDays = ageDays !== null && ageDays >= 0 ? ageDays : null;
  return {
    latest,
    fiscalYears: years.length,
    firstFiscalYear: years.length ? years[0] : null,
    lastFiscalYear: years.length ? years[years.length - 1] : null,
    sourceMix,
    latestPublishedAt,
    publishedAgeDays,
    freshness: publishedAgeDays === null ? 'unknown' : publishedAgeDays > TERMINAL_STALE_PUBLISHED_DAYS ? 'stale' : 'fresh',
  };
}
