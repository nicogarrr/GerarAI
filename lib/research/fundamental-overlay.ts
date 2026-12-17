/**
 * Overlay fundamental: precio frente a ventas, FCF y márgenes en un
 * gráfico anual con series indexadas, sin mezclar unidades. Módulo puro: la ficha ya trae las series del Terminal y el
 * precio llega de la acción de gráfico existente; aquí solo se alinean.
 *
 * Reglas de honestidad:
 * - Solo ejercicios completos (FY) consolidados, un valor por año
 *   (reportada > normalizada > calculada), como `annualSummary`.
 * - El precio es la última observación de cada año natural anterior, no
 *   prueba una sesión de cierre fiscal ni una base comparable con el BPA.
 * - CAGR solo con extremos positivos y al menos un año de distancia;
 *   en márgenes (porcentajes) se da el cambio en puntos porcentuales.
 */
import { fiscalYear, type TerminalPoint } from './terminal-summary';
import { RESEARCH_BPS_UNITS, RESEARCH_FRACTION_UNITS, RESEARCH_PERCENT_UNITS, hasUnverifiedResearchMoneyUnit } from './monetary-unit';

export type OverlaySeriesId = 'price' | 'revenue' | 'fcf' | 'margin';

export interface OverlayPoint { year: number; value: number; indexed: number; observedDate?: string }
export interface AnnualPriceObservation { year: number; value: number; observedDate: string }

export interface OverlaySeries {
    id: OverlaySeriesId;
    /** Clave de métrica origen (o 'price'). */
    metric: string;
    points: OverlayPoint[];
    /** CAGR en % entre primer y último ejercicio; null si no aplica. */
    cagr: number | null;
    /** Cambio en puntos porcentuales (solo márgenes). */
    ppChange: number | null;
    firstYear: number;
    lastYear: number;
}

export interface OverlayMetricInput {
    metric: string;
    series: ReadonlyArray<TerminalPoint>;
}

const STATUS_RANK: Record<string, number> = { reported: 0, normalized: 1, calculated: 2 };

/** Un valor por ejercicio completo consolidado, en orden ascendente. */
export function annualPoints(series: ReadonlyArray<TerminalPoint>): Array<{ year: number; value: number; unit: string }> {
    const byYear = new Map<number, { value: number; unit: string; rank: number }>();
    for (const point of series) {
        const year = fiscalYear(point.period);
        const value = point.value === null ? NaN : Number(point.value);
        if (year === null || !Number.isFinite(value)) continue;
        if (point.segment && point.segment !== 'consolidated' && point.segment !== 'total') continue;
        const rank = STATUS_RANK[point.status] ?? 3;
        const current = byYear.get(year);
        if (!current || rank < current.rank) byYear.set(year, { value, unit: (point.unit ?? '').trim(), rank });
    }
    const years = [...byYear.keys()].sort((a, b) => a - b);
    if (years.length === 0) return [];
    // Una sola unidad: la del ejercicio más reciente (nunca mezclar divisas).
    const unit = byYear.get(years[years.length - 1])!.unit;
    if (!unit || hasUnverifiedResearchMoneyUnit(unit)) return [];
    return years
        .map((year) => ({ year, ...byYear.get(year)! }))
        .filter((row) => row.unit === unit)
        .map(({ year, value, unit: rowUnit }) => ({ year, value, unit: rowUnit }));
}

/** CAGR en % entre extremos; null con signo no positivo o un solo año. */
export function seriesCagr(points: ReadonlyArray<{ year: number; value: number }>): number | null {
    if (points.length < 2) return null;
    const first = points[0];
    const last = points[points.length - 1];
    const span = last.year - first.year;
    if (span < 1 || first.value <= 0 || last.value <= 0) return null;
    return ((last.value / first.value) ** (1 / span) - 1) * 100;
}

function toOverlay(id: OverlaySeriesId, metric: string, raw: ReadonlyArray<{ year: number; value: number; observedDate?: string }>, kind: 'level' | 'margin'): OverlaySeries | null {
    const points = raw.filter((p) => Number.isFinite(p.value));
    if (points.length < 2) return null;
    const base = points[0].value;
    // Rebase a 100 solo con base positiva; con base <= 0 (FCF negativo al
    // inicio) el índice invertiría el sentido: se escala por |base| y el
    // primer punto queda en -100, que sigue leyéndose como trayectoria.
    const scale = base !== 0 ? Math.abs(base) : Math.max(...points.map((p) => Math.abs(p.value)), 1);
    const indexed = points.map((p) => ({
        year: p.year, value: p.value, indexed: (p.value / scale) * 100,
        ...(p.observedDate ? { observedDate: p.observedDate } : {}),
    }));
    const isPercent = kind === 'margin';
    return {
        id,
        metric,
        points: indexed,
        cagr: isPercent ? null : seriesCagr(points),
        ppChange: isPercent ? points[points.length - 1].value - points[0].value : null,
        firstYear: points[0].year,
        lastYear: points[points.length - 1].year,
    };
}

/** Last observed daily close in each previous calendar year, retaining its date. */
export function priorCalendarYearPrices(
    bars: ReadonlyArray<{ date: string; close: number }>,
    asOf: Date = new Date(),
): AnnualPriceObservation[] {
    const currentYear = asOf.getUTCFullYear(); // chart bars use ISO UTC dates
    if (!Number.isFinite(currentYear)) return [];
    const byYear = new Map<number, AnnualPriceObservation>();
    for (const bar of bars) {
        if (!/^\d{4}-\d{2}-\d{2}$/.test(bar.date) || !Number.isFinite(bar.close) || bar.close <= 0) continue;
        const instant = Date.parse(`${bar.date}T00:00:00Z`);
        if (!Number.isFinite(instant) || new Date(instant).toISOString().slice(0, 10) !== bar.date) continue;
        const year = Number(bar.date.slice(0, 4));
        if (year >= currentYear) continue;
        const current = byYear.get(year);
        if (!current || bar.date > current.observedDate) byYear.set(year, { year, observedDate: bar.date, value: bar.close });
    }
    return [...byYear.values()].sort((a, b) => a.year - b.year);
}

const MARGIN_METRICS = ['fcf_margin', 'operating_margin', 'gross_margin', 'net_margin'] as const;

/**
 * Construye las series del overlay desde las métricas cargadas en el
 * Terminal y los cierres observados. Devuelve solo series con >= 2 años,
 * sin derivar múltiplos de hechos que no tienen una base comprobada.
 */
export function buildFundamentalOverlay(
    metrics: ReadonlyArray<OverlayMetricInput>,
    closes: ReadonlyArray<AnnualPriceObservation>,
): OverlaySeries[] {
    const byMetric = new Map(metrics.map((m) => [m.metric, m.series]));
    const annual = (name: string) => {
        const series = byMetric.get(name);
        return series ? annualPoints(series) : [];
    };
    const out: OverlaySeries[] = [];
    const price = toOverlay('price', 'price', closes, 'level');
    if (price) out.push(price);
    const revenue = toOverlay('revenue', 'revenue', annual('revenue'), 'level');
    if (revenue) out.push(revenue);
    const fcf = toOverlay('fcf', 'free_cash_flow', annual('free_cash_flow'), 'level');
    if (fcf) out.push(fcf);
    for (const name of MARGIN_METRICS) {
        const rows = annual(name);
        if (rows.length < 2) continue;
        // Explicit rate units take priority over the legacy size heuristic.
        const unit = rows[0].unit.toLowerCase();
        // In a declared margin series only, the backend's pure is a fraction.
        const isFraction = unit === 'pure' || RESEARCH_FRACTION_UNITS.has(unit);
        const asPct = rows.map(({ year, value }) => ({
            year,
            value: RESEARCH_PERCENT_UNITS.has(unit) ? value
                : RESEARCH_BPS_UNITS.has(unit) ? value / 100
                    : isFraction || Math.abs(value) <= 1.5 ? value * 100 : value,
        }));
        const margin = toOverlay('margin', name, asPct, 'margin');
        if (margin) { out.push(margin); break; }
    }
    return out;
}
