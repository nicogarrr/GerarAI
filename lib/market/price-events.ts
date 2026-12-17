/**
 * «Precio y eventos» del gráfico de la ficha: cálculos puros sobre las velas que
 * el gráfico ya tiene (sin pedir precios nuevos) y los eventos guardados.
 * Idea de Tracking Alpha (Jera Value): precio, indicador, volumen y eventos juntos.
 */

// @ts-expect-error TS5097: node --test (--experimental-strip-types) necesita la extensión.
import { intlLocale, type Locale } from '../i18n/locale.ts';
import type { ChartColorKey } from '@/lib/charts/chart-colors';
// @ts-expect-error TS5097: idem
import { t as esT, type TranslationKey, type TranslationVars } from '../i18n/t.ts';

/** Traductor del idioma elegido; por defecto el español de referencia. */
export type EventsT = (key: TranslationKey, vars?: TranslationVars) => string;

export type PriceEventKind = 'thesis' | 'decision' | 'results' | 'ex_dividend' | 'filing' | 'insider' | 'news' | 'movement';

export interface PriceEvent {
    id: string;
    date: string;
    kind: PriceEventKind;
    title: string;
    detail?: string | null;
    source: string;
    source_url?: string | null;
}

export interface EventBar {
    date: string;
    close: number;
    high?: number | null;
    volume?: number | null;
}

export const EVENT_KINDS: Record<PriceEventKind, { label: string; short: string }> = {
    thesis: { label: 'Tesis', short: 'T' },
    decision: { label: 'Decision', short: '✓' },
    results: { label: 'Resultados', short: 'R' },
    ex_dividend: { label: 'Ex-dividendo', short: 'D' },
    filing: { label: 'Filings', short: 'F' },
    insider: { label: 'Insiders', short: 'I' },
    news: { label: 'Noticias', short: 'N' },
    movement: { label: 'Movimiento', short: 'M' },
};

/**
 * Rol de color de cada tipo (UI-14): la fuente unica es el token de
 * globals.css; canvas lo recibe como sRGB resuelto y la leyenda HTML con el
 * mismo valor computado. Nada de hex en este modulo.
 */
export const EVENT_KIND_COLOR: Record<PriceEventKind, ChartColorKey> = {
    thesis: 'eventThesis',
    decision: 'eventDecision',
    results: 'eventResults',
    ex_dividend: 'eventExDividend',
    filing: 'eventFiling',
    insider: 'eventInsider',
    news: 'eventNews',
    movement: 'eventMovement',
};

/** Clave de traducción de cada tipo de evento (la etiqueta de EVENT_KINDS es el español de referencia). */
export const EVENT_KIND_KEYS: Record<PriceEventKind, TranslationKey> = {
    thesis: 'research.chart.kindThesis',
    decision: 'research.chart.kindDecision',
    results: 'research.chart.kindResults',
    ex_dividend: 'research.chart.kindExDividend',
    filing: 'research.chart.kindFiling',
    insider: 'research.chart.kindInsider',
    news: 'research.chart.kindNews',
    movement: 'research.chart.kindMovement',
};

export const EVENT_KIND_ORDER: PriceEventKind[] = ['thesis', 'decision', 'results', 'ex_dividend', 'filing', 'insider', 'news', 'movement'];

export const VOLUME_SPIKE_RATIO = 2.5;
export const VOLUME_WINDOW = 60;

function finite(value: number | null | undefined): value is number {
    return typeof value === 'number' && Number.isFinite(value);
}

/** true si el volumen de la sesión es ≥ 2,5 veces la media de las 60 sesiones anteriores. */
export function volumeSpikeFlags(bars: EventBar[], window = VOLUME_WINDOW, ratio = VOLUME_SPIKE_RATIO): boolean[] {
    return bars.map((bar, index) => {
        if (!finite(bar.volume) || bar.volume <= 0) return false;
        const previous = bars.slice(Math.max(0, index - window), index).map((b) => b.volume).filter((v): v is number => finite(v) && v > 0);
        if (previous.length < Math.min(20, window)) return false;
        const average = previous.reduce((sum, v) => sum + v, 0) / previous.length;
        return average > 0 && bar.volume >= ratio * average;
    });
}

const round2 = (value: number) => Math.round(value * 100) / 100;

/**
 * Distancia al objetivo de analistas en % frente a un precio (el último del tramo): +52,18 = potencial,
 * negativo = el precio ya supera el objetivo. Misma cuenta que el antiguo panel «Distancia al objetivo».
 * null si falta el objetivo o el precio (no se inventa).
 */
export function targetDistancePercent(target: number | null | undefined, close: number | null | undefined): number | null {
    if (!finite(target) || target <= 0 || !finite(close) || close <= 0) return null;
    return round2((target / close - 1) * 100);
}

/** Eventos dentro del tramo visible (ambos extremos incluidos), los más recientes primero. */
export function eventsInRange<T extends { date: string; id: string }>(events: T[], from: string | undefined, to: string | undefined): T[] {
    if (!from || !to) return [];
    const lo = from.slice(0, 10);
    const hi = to.slice(0, 10);
    return events
        .filter((e) => e.date >= lo && e.date <= hi)
        .sort((a, b) => (a.date === b.date ? b.id.localeCompare(a.id) : b.date.localeCompare(a.date)));
}

export interface DayMarker {
    date: string;
    kinds: PriceEventKind[];
    count: number;
    text: string;
    colorKey: ChartColorKey;
}

/** Una marca por día: los días con varios eventos se juntan y muestran cuántos hay. */
export function markersByDay(events: PriceEvent[], hidden: ReadonlySet<PriceEventKind>): DayMarker[] {
    const byDay = new Map<string, PriceEvent[]>();
    for (const event of events) {
        if (hidden.has(event.kind)) continue;
        const list = byDay.get(event.date) ?? [];
        list.push(event);
        byDay.set(event.date, list);
    }
    return [...byDay.entries()]
        .sort(([a], [b]) => a.localeCompare(b))
        .map(([date, list]) => {
            const kinds = EVENT_KIND_ORDER.filter((kind) => list.some((e) => e.kind === kind));
            const first = EVENT_KINDS[kinds[0]];
            return {
                date,
                kinds,
                count: list.length,
                text: list.length > 1 ? `${list.length}` : first.short,
                colorKey: kinds.length > 1 ? 'eventMixed' : EVENT_KIND_COLOR[kinds[0]],
            };
        });
}

/**
 * Tamaño del marcador de un día. En lightweight-charts `size` es un
 * multiplicador del espaciado entre barras, no un radio en píxeles: con el
 * rango por defecto (1M, ~22 sesiones en ~900 px) un multiplicador de 1-1,4
 * dibujaba círculos de varias decenas de píxeles que tapaban la línea
 * (puntos gigantes, auditoría ficha 17-dic). Por eso el multiplicador se
 * acota dos veces: un techo absoluto menor que el histórico y, cuando se
 * conoce el espaciado real entre barras, el que deja el punto en ~10 px
 * (13 px si el día junta varios eventos; algo menos en móvil). El punto
 * sigue siendo localizable por color y letra/cuenta, y el detalle se abre
 * tocando el día entero en el lienzo o desde la lista «Eventos del
 * periodo»: el área táctil no depende del radio del círculo.
 */
export function markerSize(count: number, wide: boolean, barSpacingPx?: number): number {
    const cap = count > 1 ? (wide ? 0.85 : 0.65) : (wide ? 0.65 : 0.5);
    if (typeof barSpacingPx !== 'number' || !Number.isFinite(barSpacingPx) || barSpacingPx <= 0) return cap;
    const targetPx = count > 1 ? (wide ? 13 : 11) : (wide ? 10 : 8);
    return Math.min(cap, Math.max(0.2, targetPx / barSpacingPx));
}

/**
 * Más allá de ~1.500 barras (≈6 años diarios; el rango Máx supera las 11.000)
 * los marcadores de eventos se funden en una banda continua que tapa la línea
 * de precio: con 34 barras por píxel ya no hay nada que leer encima de cada
 * barra. En esos tramos el gráfico va limpio y los eventos se consultan en la
 * lista «Eventos del período», que sigue mostrándolos todos. Hasta 5A
 * (1.256 barras) los marcadores siguen siendo legibles y se conservan.
 */
export const MARKERS_MAX_BARS = 1500;

export function markersForBars<T>(markers: T[], barCount: number): T[] {
    return barCount > MARKERS_MAX_BARS ? [] : markers;
}

/** Velas desde la primera compra (incluida). */
export function barsSince<T extends { date: string }>(bars: T[], firstDate: string | null | undefined): T[] {
    if (!firstDate) return bars;
    const day = firstDate.slice(0, 10);
    return bars.filter((bar) => bar.date.slice(0, 10) >= day);
}

export const MOVE_SIGMA = 2.5;
export const MOVE_MIN_PCT = 0.04;

export interface Movement {
    date: string;
    change: number;
    volumeRatio: number | null;
    byPrice: boolean;
    byVolume: boolean;
}

/**
 * «Movimiento»: |variación diaria| ≥ máx(2,5 σ de las 60 sesiones previas, 4 %) o volumen ≥ 2,5× su media.
 * Sin 20 sesiones previas no se juzga (no hay σ fiable).
 */
export function detectMovements(bars: EventBar[], window = VOLUME_WINDOW): Movement[] {
    const returns = bars.map((bar, i) => (i > 0 && finite(bars[i - 1].close) && bars[i - 1].close > 0 && finite(bar.close) ? bar.close / bars[i - 1].close - 1 : null));
    const out: Movement[] = [];
    for (let i = 1; i < bars.length; i += 1) {
        const change = returns[i];
        if (change == null) continue;
        const previous = returns.slice(Math.max(1, i - window), i).filter((r): r is number => r != null);
        if (previous.length < 20) continue;
        const mean = previous.reduce((s, r) => s + r, 0) / previous.length;
        const sigma = Math.sqrt(previous.reduce((s, r) => s + (r - mean) ** 2, 0) / (previous.length - 1));
        const volumes = bars.slice(Math.max(0, i - window), i).map((b) => b.volume).filter((v): v is number => finite(v) && v > 0);
        const avgVolume = volumes.length >= 20 ? volumes.reduce((s, v) => s + v, 0) / volumes.length : null;
        const volume = bars[i].volume;
        const volumeRatio = avgVolume && finite(volume) ? volume / avgVolume : null;
        const byPrice = Math.abs(change) >= Math.max(MOVE_SIGMA * sigma, MOVE_MIN_PCT);
        const byVolume = volumeRatio != null && volumeRatio >= VOLUME_SPIKE_RATIO;
        if (byPrice || byVolume) out.push({ date: bars[i].date.slice(0, 10), change, volumeRatio, byPrice, byVolume });
    }
    return out;
}

const pctText = (value: number, locale: Locale) => `${value > 0 ? '+' : ''}${(value * 100).toLocaleString(intlLocale(locale), { maximumFractionDigits: 1, minimumFractionDigits: 1 })}${locale === 'es' ? ' %' : '%'}`;

function shiftDay(day: string, delta: number): string {
    return new Date(Date.parse(`${day}T00:00:00Z`) + delta * 86_400_000).toISOString().slice(0, 10);
}

/**
 * «¿Por qué se movió?»: cada movimiento como evento, con lo que pasó ese día (±1) o «Sin noticias ese día».
 * Nunca afirma la causa: «puede explicarlo».
 */
export function movementEvents(movements: Movement[], events: PriceEvent[], ti: EventsT = esT, locale: Locale = 'es'): PriceEvent[] {
    return movements.map((move) => {
        const near = events.filter((e) => e.kind !== 'movement' && e.date >= shiftDay(move.date, -1) && e.date <= shiftDay(move.date, 1));
        const parts: string[] = [];
        if (move.byPrice) parts.push(ti('research.chart.moveDay', { pct: pctText(move.change, locale) }));
        if (move.byVolume && move.volumeRatio != null) parts.push(ti('research.chart.moveVolume', { ratio: move.volumeRatio.toLocaleString(intlLocale(locale), { maximumFractionDigits: 1 }) }));
        const detail = near.length
            ? `${ti('research.chart.moveMaybe')}\n${near.map((e) => `· ${e.date} ${ti(EVENT_KIND_KEYS[e.kind])}: ${e.title} (${e.source})`).join('\n')}`
            : ti('research.chart.moveNoNews');
        return {
            id: `movement-${move.date}`,
            date: move.date,
            kind: 'movement' as const,
            title: ti('research.chart.moveTitle', { parts: parts.join(', ') }),
            detail,
            source: ti('research.chart.moveSource'),
            source_url: null,
        };
    });
}

/** Orden de materialidad para el panel del día: lo que puede mover la tesis primero. */
export const DAY_KIND_PRIORITY: PriceEventKind[] = ['results', 'filing', 'insider', 'ex_dividend', 'movement', 'news'];

/** Eventos de un día, materiales primero; dentro de cada tipo, orden estable por id. */
export function dayEvents(events: PriceEvent[], date: string, hidden: ReadonlySet<PriceEventKind> = new Set()): PriceEvent[] {
    return events
        .filter((event) => event.date === date && !hidden.has(event.kind))
        .sort((a, b) => DAY_KIND_PRIORITY.indexOf(a.kind) - DAY_KIND_PRIORITY.indexOf(b.kind) || a.id.localeCompare(b.id, undefined, { numeric: true }));
}

export interface DaySummary {
    total: number;
    /** Titulares que se enseñan sin desplegar (materiales primero). */
    shown: PriceEvent[];
    /** Cuántos quedan tras «ver más» (p. ej. 11 noticias más de un día con 14). */
    rest: number;
}

/** Resumen del día sin ruido: como mucho `limit` titulares, el resto se cuenta. */
export function summarizeDay(events: PriceEvent[], date: string, hidden: ReadonlySet<PriceEventKind> = new Set(), limit = 5): DaySummary {
    const all = dayEvents(events, date, hidden);
    return { total: all.length, shown: all.slice(0, limit), rest: Math.max(0, all.length - limit) };
}

/** Cierre del día y variación frente a la sesión anterior del tramo; null si no hay vela o previa. */
export function barDayChange(bars: EventBar[], date: string): { close: number; changePct: number | null } | null {
    const index = bars.findIndex((bar) => bar.date.slice(0, 10) === date);
    if (index < 0 || !finite(bars[index].close)) return null;
    const previous = index > 0 ? bars[index - 1].close : null;
    return {
        close: bars[index].close,
        changePct: finite(previous) && previous > 0 ? round2((bars[index].close / previous - 1) * 100) : null,
    };
}

/** Dia (YYYY-MM-DD) de un clic de lightweight-charts: la serie diaria usa
 * string, la horaria timestamp UTC y la libreria puede devolver el objeto
 * BusinessDay {year, month, day}; cualquier otra forma es null, nunca una
 * fecha inventada ni un RangeError de Date invalida. */
export function chartClickDay(time: unknown): string | null {
    if (typeof time === 'string') return /^\d{4}-\d{2}-\d{2}/.test(time) ? time.slice(0, 10) : null;
    if (typeof time === 'number' && Number.isFinite(time)) {
        const date = new Date(time * 1000);
        return Number.isNaN(date.getTime()) ? null : date.toISOString().slice(0, 10);
    }
    if (time && typeof time === 'object') {
        const { year, month, day } = time as { year?: unknown; month?: unknown; day?: unknown };
        if ([year, month, day].every((v) => typeof v === 'number' && Number.isInteger(v))) {
            const pad = (v: number) => String(v).padStart(2, '0');
            return `${year}-${pad(month as number)}-${pad(day as number)}`;
        }
    }
    return null;
}
