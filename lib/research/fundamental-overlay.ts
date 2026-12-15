/**
 * Overlay fundamental (estilo ROIC AI): precio frente a ventas, FCF,
 * márgenes y múltiplo en un mismo gráfico anual, cada serie rebasada a
 * 100 en su primer ejercicio para comparar trayectorias sin mezclar
 * unidades. Módulo puro: la ficha ya trae las series del Terminal y el
 * precio llega de la acción de gráfico existente; aquí solo se alinean.
 *
 * Reglas de honestidad:
 * - Solo ejercicios completos (FY) consolidados, un valor por año
 *   (reportada > normalizada > calculada), como `annualSummary`.
 * - El múltiplo no se inventa: es PER derivado = cierre de fin de año /
 *   BPA diluido del ejercicio, solo cuando ambos existen y el BPA > 0.
 * - CAGR solo con extremos positivos y al menos un año de distancia;
 *   en márgenes (porcentajes) se da el cambio en puntos porcentuales.
 */
import { fiscalYear, type TerminalPoint } from './terminal-summary';

export type OverlaySeriesId = 'price' | 'revenue' | 'fcf' | 'margin' | 'multiple';

export interface OverlayPoint { year: number; value: number; indexed: number }

export interface OverlaySeries {
    id: OverlaySeriesId;
    /** Clave de métrica origen (o 'derived_pe' / 'price'). */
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

function toOverlay(id: OverlaySeriesId, metric: string, raw: Array<{ year: number; value: number }>, kind: 'level' | 'margin'): OverlaySeries | null {
    const points = raw.filter((p) => Number.isFinite(p.value));
    if (points.length < 2) return null;
    const base = points[0].value;
    // Rebase a 100 solo con base positiva; con base <= 0 (FCF negativo al
    // inicio) el índice invertiría el sentido: se escala por |base| y el
    // primer punto queda en -100, que sigue leyéndose como trayectoria.
    const scale = base !== 0 ? Math.abs(base) : Math.max(...points.map((p) => Math.abs(p.value)), 1);
    const indexed = points.map((p) => ({ year: p.year, value: p.value, indexed: (p.value / scale) * 100 }));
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

/** Cierre de fin de año por ejercicio desde las barras diarias. */
export function yearEndCloses(bars: ReadonlyArray<{ date: string; close: number }>): Array<{ year: number; value: number }> {
    const byYear = new Map<number, { date: string; value: number }>();
    for (const bar of bars) {
        const match = /^(\d{4})-\d{2}-\d{2}/.exec(bar.date);
        if (!match || !Number.isFinite(bar.close) || bar.close <= 0) continue;
        const year = Number(match[1]);
        const current = byYear.get(year);
        if (!current || bar.date > current.date) byYear.set(year, { date: bar.date, value: bar.close });
    }
    return [...byYear.entries()].sort((a, b) => a[0] - b[0]).map(([year, row]) => ({ year, value: row.value }));
}

const MARGIN_METRICS = ['fcf_margin', 'operating_margin', 'gross_margin', 'net_margin'] as const;

/**
 * Construye las series del overlay desde las métricas cargadas en el
 * Terminal y los cierres anuales. Devuelve solo series con >= 2 años;
 * el orden es precio, ventas, FCF, margen, múltiplo.
 */
export function buildFundamentalOverlay(
    metrics: ReadonlyArray<OverlayMetricInput>,
    closes: ReadonlyArray<{ year: number; value: number }>,
): OverlaySeries[] {
    const byMetric = new Map(metrics.map((m) => [m.metric, m.series]));
    const annual = (name: string) => {
        const series = byMetric.get(name);
        return series ? annualPoints(series) : [];
    };
    const out: OverlaySeries[] = [];
    const price = toOverlay('price', 'price', [...closes], 'level');
    if (price) out.push(price);
    const revenue = toOverlay('revenue', 'revenue', annual('revenue'), 'level');
    if (revenue) out.push(revenue);
    const fcf = toOverlay('fcf', 'free_cash_flow', annual('free_cash_flow'), 'level');
    if (fcf) out.push(fcf);
    for (const name of MARGIN_METRICS) {
        const rows = annual(name);
        if (rows.length < 2) continue;
        // Márgenes guardados como fracción (0,25) o porcentaje (25): se
        // normaliza a puntos porcentuales para el cambio en pp.
        const asPct = rows.map((row) => ({
            year: row.year,
            value: row.unit === '%' || row.unit.toLowerCase() === 'percent' || Math.abs(row.value) > 1.5 ? row.value : row.value * 100,
        }));
        const margin = toOverlay('margin', name, asPct, 'margin');
        if (margin) { out.push(margin); break; }
    }
    const eps = new Map(annual('eps_diluted').map((row) => [row.year, row.value]));
    const pe = closes
        .filter((close) => (eps.get(close.year) ?? 0) > 0)
        .map((close) => ({ year: close.year, value: close.value / eps.get(close.year)! }))
        .filter((row) => row.value > 0 && row.value < 1000);
    const multiple = toOverlay('multiple', 'derived_pe', pe, 'level');
    if (multiple) out.push(multiple);
    return out;
}
