import {
    cciSeries, kstSeries, macdSeries, momentumSeries, rsiSeries, smaSeries, stochasticSeries, williamsRSeries, type TechnicalBar,
} from './technical';

/**
 * Eventos técnicos fechados (alcista/bajista) sobre barras diarias o
 * semanales, para la tarjeta de la ficha de empresa.
 *
 * Reglas de veracidad:
 * - Un evento pertenece a la barra que lo produce y solo usa datos de barras
 *   ≤ esa barra: una vez emitido no cambia al llegar barras nuevas.
 * - Sin repintado: solo emiten barras CONFIRMADAS, las anteriores a
 *   `confirmedThrough` (exclusivo). En diario se pasa la fecha de hoy (la
 *   barra de hoy puede moverse); en semanal, el lunes de la semana en curso
 *   (la semana abierta no emite).
 * - MACD: la EMA no lleva null de calentamiento (va sembrada en el primer
 *   cierre), así que los cruces solo cuentan con la serie asentada: barra
 *   ≥ lento + señal - 1 (26 + 9 - 1 = 34). Reserva del auditor, #6256.
 */

export type TechnicalEventDirection = 'alcista' | 'bajista';
export type TechnicalEventIndicator = 'macd' | 'rsi' | 'stochastic' | 'momentum' | 'kst' | 'cci' | 'williams' | 'ma';
export type TechnicalEventKind =
    | 'macd_signal_cross'
    | 'rsi_band_exit'
    | 'stochastic_zone_cross'
    | 'momentum_zero_cross'
    | 'kst_signal_cross'
    | 'cci_band_exit'
    | 'williams_band_exit'
    | 'ma_cross_short'
    | 'ma_cross_long';

export type TechnicalEvent = {
    /** Fecha de la barra que produjo la señal (AAAA-MM-DD). */
    date: string;
    indicator: TechnicalEventIndicator;
    kind: TechnicalEventKind;
    direction: TechnicalEventDirection;
};

/** Los cruces de MACD solo cuentan con la EMA asentada: lento + señal - 1. */
export const MACD_EVENT_MIN_BARS = 26 + 9 - 1;
/** Ventana del resumen diario: ~3 meses de sesiones confirmadas. */
export const DAILY_EVENT_WINDOW_BARS = 63;
/** Ventana del resumen semanal: ~6 meses de semanas cerradas. */
export const WEEKLY_EVENT_WINDOW_BARS = 26;

const RSI_OVERSOLD = 30;
const RSI_OVERBOUGHT = 70;
const STOCH_OVERSOLD = 20;
const STOCH_OVERBOUGHT = 80;
const CCI_LOW = -100;
const CCI_HIGH = 100;
const WILLIAMS_OVERSOLD = -80;
const WILLIAMS_OVERBOUGHT = -20;
/** Cruces de medias: 21/50 (corto) y 50/200 (largo: cruz dorada / cruz de la muerte). */
export const MA_PERIODS = { short: 21, mid: 50, long: 200 } as const;

function crossUp(prev: number | null, next: number | null, level: number): boolean {
    return prev !== null && next !== null && prev <= level && next > level;
}

function crossDown(prev: number | null, next: number | null, level: number): boolean {
    return prev !== null && next !== null && prev >= level && next < level;
}

function crossUpPair(prevA: number | null, prevB: number | null, nextA: number | null, nextB: number | null): boolean {
    return prevA !== null && prevB !== null && nextA !== null && nextB !== null && prevA <= prevB && nextA > nextB;
}

function crossDownPair(prevA: number | null, prevB: number | null, nextA: number | null, nextB: number | null): boolean {
    return prevA !== null && prevB !== null && nextA !== null && nextB !== null && prevA >= prevB && nextA < nextB;
}

/**
 * Eventos en orden cronológico. `confirmedThrough` es exclusivo: una barra
 * con fecha >= confirmedThrough puede seguir moviéndose y NUNCA emite.
 */
export function detectTechnicalEvents(bars: readonly TechnicalBar[], confirmedThrough: string): TechnicalEvent[] {
    const events: TechnicalEvent[] = [];
    const closes = bars.map((bar) => bar.close);
    const { macd, signal } = macdSeries(closes);
    const rsi = rsiSeries(closes);
    const { k, d } = stochasticSeries(bars);
    const momentum = momentumSeries(closes);
    const kst = kstSeries(closes);
    const cci = cciSeries(bars);
    const williams = williamsRSeries(bars);
    const ma21 = smaSeries(closes, MA_PERIODS.short);
    const ma50 = smaSeries(closes, MA_PERIODS.mid);
    const ma200 = smaSeries(closes, MA_PERIODS.long);
    for (let i = 1; i < bars.length; i++) {
        const date = bars[i].date;
        if (date >= confirmedThrough) continue;
        if (i >= MACD_EVENT_MIN_BARS) {
            if (crossUpPair(macd[i - 1], signal[i - 1], macd[i], signal[i])) {
                events.push({ date, indicator: 'macd', kind: 'macd_signal_cross', direction: 'alcista' });
            } else if (crossDownPair(macd[i - 1], signal[i - 1], macd[i], signal[i])) {
                events.push({ date, indicator: 'macd', kind: 'macd_signal_cross', direction: 'bajista' });
            }
        }
        if (crossUp(rsi[i - 1], rsi[i], RSI_OVERSOLD)) {
            events.push({ date, indicator: 'rsi', kind: 'rsi_band_exit', direction: 'alcista' });
        } else if (crossDown(rsi[i - 1], rsi[i], RSI_OVERBOUGHT)) {
            events.push({ date, indicator: 'rsi', kind: 'rsi_band_exit', direction: 'bajista' });
        }
        if (k[i] !== null && crossUpPair(k[i - 1], d[i - 1], k[i], d[i]) && k[i]! <= STOCH_OVERSOLD) {
            events.push({ date, indicator: 'stochastic', kind: 'stochastic_zone_cross', direction: 'alcista' });
        } else if (k[i] !== null && crossDownPair(k[i - 1], d[i - 1], k[i], d[i]) && k[i]! >= STOCH_OVERBOUGHT) {
            events.push({ date, indicator: 'stochastic', kind: 'stochastic_zone_cross', direction: 'bajista' });
        }
        if (crossUp(momentum[i - 1], momentum[i], 0)) {
            events.push({ date, indicator: 'momentum', kind: 'momentum_zero_cross', direction: 'alcista' });
        } else if (crossDown(momentum[i - 1], momentum[i], 0)) {
            events.push({ date, indicator: 'momentum', kind: 'momentum_zero_cross', direction: 'bajista' });
        }
        if (crossUpPair(kst.kst[i - 1], kst.signal[i - 1], kst.kst[i], kst.signal[i])) {
            events.push({ date, indicator: 'kst', kind: 'kst_signal_cross', direction: 'alcista' });
        } else if (crossDownPair(kst.kst[i - 1], kst.signal[i - 1], kst.kst[i], kst.signal[i])) {
            events.push({ date, indicator: 'kst', kind: 'kst_signal_cross', direction: 'bajista' });
        }
        if (crossUp(cci[i - 1], cci[i], CCI_LOW)) {
            events.push({ date, indicator: 'cci', kind: 'cci_band_exit', direction: 'alcista' });
        } else if (crossDown(cci[i - 1], cci[i], CCI_HIGH)) {
            events.push({ date, indicator: 'cci', kind: 'cci_band_exit', direction: 'bajista' });
        }
        if (crossUp(williams[i - 1], williams[i], WILLIAMS_OVERSOLD)) {
            events.push({ date, indicator: 'williams', kind: 'williams_band_exit', direction: 'alcista' });
        } else if (crossDown(williams[i - 1], williams[i], WILLIAMS_OVERBOUGHT)) {
            events.push({ date, indicator: 'williams', kind: 'williams_band_exit', direction: 'bajista' });
        }
        if (crossUpPair(ma21[i - 1], ma50[i - 1], ma21[i], ma50[i])) {
            events.push({ date, indicator: 'ma', kind: 'ma_cross_short', direction: 'alcista' });
        } else if (crossDownPair(ma21[i - 1], ma50[i - 1], ma21[i], ma50[i])) {
            events.push({ date, indicator: 'ma', kind: 'ma_cross_short', direction: 'bajista' });
        }
        if (crossUpPair(ma50[i - 1], ma200[i - 1], ma50[i], ma200[i])) {
            events.push({ date, indicator: 'ma', kind: 'ma_cross_long', direction: 'alcista' });
        } else if (crossDownPair(ma50[i - 1], ma200[i - 1], ma50[i], ma200[i])) {
            events.push({ date, indicator: 'ma', kind: 'ma_cross_long', direction: 'bajista' });
        }
    }
    return events;
}

export type TechnicalEventsSummary = {
    /** Eventos de la ventana, más recientes primero. */
    events: TechnicalEvent[];
    bullish: number;
    bearish: number;
    /** Barras confirmadas consideradas (las que tienen fecha < confirmedThrough). */
    confirmedBars: number;
    /** Fecha de la última barra confirmada; null si no hay ninguna. */
    observedUntil: string | null;
    windowBars: number;
};

/** Resumen sobre las últimas `windowBars` barras confirmadas de la serie dada. */
export function summarizeTechnicalEvents(
    bars: readonly TechnicalBar[],
    confirmedThrough: string,
    windowBars: number,
): TechnicalEventsSummary {
    const confirmedCount = bars.filter((bar) => bar.date < confirmedThrough).length;
    const windowStart = Math.max(0, confirmedCount - windowBars);
    const events = detectTechnicalEvents(bars, confirmedThrough)
        .filter((event) => {
            const index = bars.findIndex((bar) => bar.date === event.date);
            return index >= windowStart;
        })
        .sort((a, b) => b.date.localeCompare(a.date));
    return {
        events,
        bullish: events.filter((event) => event.direction === 'alcista').length,
        bearish: events.filter((event) => event.direction === 'bajista').length,
        confirmedBars: confirmedCount,
        observedUntil: confirmedCount > 0 ? bars[confirmedCount - 1].date : null,
        windowBars,
    };
}

/** Lunes (AAAA-MM-DD) de la semana ISO que contiene `date` (AAAA-MM-DD). */
export function isoWeekMonday(date: string): string {
    const day = new Date(`${date}T00:00:00Z`);
    day.setUTCDate(day.getUTCDate() - ((day.getUTCDay() + 6) % 7));
    return day.toISOString().slice(0, 10);
}
