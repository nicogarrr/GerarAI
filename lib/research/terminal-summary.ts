import { RESEARCH_BPS_UNITS, RESEARCH_FRACTION_UNITS, RESEARCH_PERCENT_UNITS, hasUnverifiedResearchMoneyUnit, researchMoneyUnit } from './monetary-unit';

/**
 * Resumen determinista de la serie anual de una métrica del Terminal (sin
 * modelo): años cubiertos, media, mínimo y máximo y, para importes y acciones,
 * la tasa de crecimiento anual compuesta (TACC/CAGR) entre el primer y el
 * último ejercicio. Solo ejercicios completos (FY) consolidados con valor;
 * un año = una cifra (reportada > normalizada > calculada).
 */
export interface TerminalPoint {
  period: string;
  fiscal_year?: number | null;
  value: string | number | null;
  unit: string;
  status: string;
  segment: string | null;
}

export interface AnnualSummary {
  years: number;
  firstYear: number;
  lastYear: number;
  unit: string;
  mean: number;
  min: { year: number; value: number };
  max: { year: number; value: number };
  /** null si no aplica (ratios/porcentajes, signo cambiante o un solo año). */
  cagr: number | null;
  /** Por qué no hay TACC, cuando no la hay. */
  cagrReason: 'ratio' | 'sign' | 'single_year' | null;
}

const OTHER_NON_CAGR_UNITS = new Set(['x', 'times', 'pure']);
const STATUS_RANK: Record<string, number> = { reported: 0, normalized: 1, calculated: 2 };

/** Año fiscal de un periodo anual («2024-12-31:FY», «FY2024», «2024»); null si no es anual. */
export function fiscalYear(period: string): number | null {
  const dated = /^(\d{4})-\d{2}-\d{2}:FY$/.exec(period);
  if (dated) return Number(dated[1]);
  const fy = /^FY\s?(\d{4})$/i.exec(period) ?? /^(\d{4})$/.exec(period);
  return fy ? Number(fy[1]) : null;
}

function isConsolidated(segment: string | null): boolean {
  return !segment || segment === 'consolidated' || segment === 'total';
}

export function annualSummary(series: TerminalPoint[]): AnnualSummary | null {
  const byYear = new Map<number, { value: number; unit: string; rank: number }>();
  for (const point of series) {
    const periodYear = fiscalYear(point.period);
    const year = periodYear !== null && typeof point.fiscal_year === 'number' && Number.isInteger(point.fiscal_year)
      ? point.fiscal_year
      : periodYear;
    const value = point.value === null ? NaN : Number(point.value);
    if (year === null || !Number.isFinite(value) || !isConsolidated(point.segment)) continue;
    const rank = STATUS_RANK[point.status] ?? 3;
    const current = byYear.get(year);
    if (!current || rank < current.rank) byYear.set(year, { value, unit: (point.unit ?? '').trim(), rank });
  }
  if (byYear.size === 0) return null;
  // Una sola unidad: la del ejercicio más reciente (nunca se mezclan USD y EUR).
  const years = [...byYear.keys()].sort((a, b) => a - b);
  const unit = byYear.get(years[years.length - 1])!.unit;
  if (!unit || hasUnverifiedResearchMoneyUnit(unit)) return null;
  const rows = years.map((year) => ({ year, ...byYear.get(year)! })).filter((row) => row.unit === unit);
  const first = rows[0];
  const last = rows[rows.length - 1];
  let min = first;
  let max = first;
  for (const row of rows) {
    if (row.value < min.value) min = row;
    if (row.value > max.value) max = row;
  }
  const mean = rows.reduce((sum, row) => sum + row.value, 0) / rows.length;
  const span = last.year - first.year;
  let cagr: number | null = null;
  let cagrReason: AnnualSummary['cagrReason'] = null;
  const lower = unit.toLowerCase();
  if (RESEARCH_FRACTION_UNITS.has(lower) || RESEARCH_PERCENT_UNITS.has(lower)
    || RESEARCH_BPS_UNITS.has(lower) || OTHER_NON_CAGR_UNITS.has(lower)) cagrReason = 'ratio';
  else if (span < 1) cagrReason = 'single_year';
  else if (first.value <= 0 || last.value <= 0) cagrReason = 'sign';
  else cagr = ((last.value / first.value) ** (1 / span) - 1) * 100;
  return {
    years: rows.length, firstYear: first.year, lastYear: last.year, unit, mean,
    min: { year: min.year, value: min.value }, max: { year: max.year, value: max.value }, cagr, cagrReason,
  };
}

interface ComparableTerminalPoint extends TerminalPoint {
  fiscal_year: number | null;
  fiscal_quarter: string | null;
  frequency: string;
  comparison_basis?: string;
}

/** Latest annual snapshot versus exactly three preceding snapshots, not a point-in-time backtest. */
export function precedingThreeAnnualCloses(series: ReadonlyArray<ComparableTerminalPoint>) {
  const rows = series.filter((p) => p.frequency === 'annual' && isConsolidated(p.segment));
  if (rows.length < 4 || rows.some((p) => typeof p.fiscal_year !== 'number' || !Number.isInteger(p.fiscal_year))) return null;
  const ordered = rows.sort((a, b) => (b.fiscal_year ?? 0) - (a.fiscal_year ?? 0));
  const latest = ordered[0];
  if (ordered[4]?.fiscal_year === ordered[3].fiscal_year) return null;
  const latestYear = latest.fiscal_year;
  if (latestYear === null) return null;
  const unit = latest.unit;
  if (!/^[A-Z]{3}$/.test(unit) || researchMoneyUnit(unit)?.kind !== 'major') return null;
  const points: { end: number; value: number }[] = [];
  for (const [offset, point] of ordered.slice(0, 4).entries()) {
    if (point.fiscal_year !== latestYear - offset || point.fiscal_quarter !== 'FY'
      || point.segment !== 'consolidated' || point.status !== 'reported'
      || point.comparison_basis !== 'sec-us-gaap-assets' || point.unit !== unit) return null;
    const match = /^(\d{4}-\d{2}-\d{2}):FY$/.exec(point.period);
    const end = match ? Date.parse(match[1]) : NaN;
    const value = point.value === null || (typeof point.value === 'string' && !/^-?\d+(?:\.\d+)?$/.test(point.value))
      ? NaN : Number(point.value);
    if (!Number.isFinite(end) || new Date(end).toISOString().slice(0, 10) !== match?.[1] || !Number.isFinite(value) || value < 0) return null;
    const previous = points[offset - 1];
    if (previous) {
      const days = (previous.end - end) / 86_400_000;
      if (days < 350 || days > 380) return null;
    }
    points.push({ value, end });
  }
  const mean = points.slice(1).reduce((total, point) => total + point.value / 3, 0);
  if (!Number.isFinite(mean)) return null;
  return { unit, value: points[0].value, year: latestYear, from: latestYear - 3, to: latestYear - 1, mean };
}
