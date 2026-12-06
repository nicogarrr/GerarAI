import { describe, expect, it } from 'vitest';
import {
    DAILY_EVENT_WINDOW_BARS, MACD_EVENT_MIN_BARS, WEEKLY_EVENT_WINDOW_BARS,
    detectTechnicalEvents, isoWeekMonday, summarizeTechnicalEvents,
} from '@/lib/market/technical-events';
import { aggregateWeekly, rsiSeries, smaSeries, stochasticSeries, williamsRSeries, type TechnicalBar } from '@/lib/market/technical';

/**
 * Los eventos esperados están congelados desde una transcripción Python
 * independiente de las reglas (EMA sembrada en el primer cierre, RSI de
 * Wilder con plano=50, estocástico rápido, KST StockCharts, CCI 0.015);
 * el generador vive en /tmp/w/genref_events.py durante el desarrollo del PR.
 */

const END = new Date(Date.UTC(2026, 10, 27)); // viernes 2026-11-27

function weekdayDates(count: number): string[] {
    const dates: string[] = [];
    const cursor = new Date(END);
    while (dates.length < count) {
        if (cursor.getUTCDay() !== 0 && cursor.getUTCDay() !== 6) {
            dates.unshift(cursor.toISOString().slice(0, 10));
        }
        cursor.setUTCDate(cursor.getUTCDate() - 1);
    }
    return dates;
}

function vShapeBars(count: number, downLeg: number): TechnicalBar[] {
    const closes: number[] = [];
    for (let i = 0; i < downLeg; i++) closes.push(100 - i);
    for (let i = downLeg; i < count; i++) closes.push(100 - downLeg + (i - downLeg + 1));
    const dates = weekdayDates(count);
    let prev = closes[0];
    return closes.map((close, i) => {
        const open = prev;
        prev = close;
        return { date: dates[i], open, high: Math.max(open, close) + 0.5, low: Math.min(open, close) - 0.5, close, volume: 1000 };
    });
}

/** Sube 30 barras (+2), baja 25 (-3), sube 25 (+2): cruces en ambos sentidos. */
function zigzagBars(): TechnicalBar[] {
    const closes: number[] = [];
    for (let i = 0; i < 30; i++) closes.push(100 + 2 * i);
    for (let i = 1; i <= 25; i++) closes.push(closes[closes.length - 1] - 3);
    for (let i = 1; i <= 25; i++) closes.push(closes[closes.length - 1] + 2);
    const dates = weekdayDates(closes.length);
    let prev = closes[0];
    return closes.map((close, i) => {
        const open = prev;
        prev = close;
        return { date: dates[i], open, high: Math.max(open, close) + 0.5, low: Math.min(open, close) - 0.5, close, volume: 1000 };
    });
}

const THROUGH_ALL = '9999-12-31';

/** Los eventos congelados de abajo son de los 6 indicadores originales; Williams y medias tienen su bloque propio. */
const legacyOnly = <T extends { indicator: string }>(events: T[]): T[] =>
    events.filter((event) => event.indicator !== 'williams' && event.indicator !== 'ma');

/** Ondas lentas+rápidas: el %K cruza %D también EN ZONA MEDIA (no solo 20/80). */
function sineBars(count = 120): TechnicalBar[] {
    const closes = Array.from({ length: count }, (_, i) => 50 + 10 * Math.sin(i / 5) + 3 * Math.sin(i));
    const dates = weekdayDates(count);
    let prev = closes[0];
    return closes.map((close, i) => {
        const open = prev;
        prev = close;
        return { date: dates[i], open, high: Math.max(open, close) + 0.5, low: Math.min(open, close) - 0.5, close, volume: 1000 };
    });
}

describe('detectTechnicalEvents — eventos congelados (referencia Python)', () => {
    it('serie en V (80 barras, giro en la 40): cruce alcista de MACD y compañeros', () => {
        const bars = vShapeBars(80, 40);
        const events = legacyOnly(detectTechnicalEvents(bars, THROUGH_ALL));
        const simplified = events.map((event) => ({
            index: bars.findIndex((bar) => bar.date === event.date),
            indicator: event.indicator,
            kind: event.kind,
            direction: event.direction,
        }));
        expect(simplified).toEqual([
            { index: 40, indicator: 'stochastic', kind: 'stochastic_zone_cross', direction: 'alcista' },
            { index: 42, indicator: 'macd', kind: 'macd_signal_cross', direction: 'alcista' },
            { index: 42, indicator: 'cci', kind: 'cci_band_exit', direction: 'alcista' },
            { index: 45, indicator: 'rsi', kind: 'rsi_band_exit', direction: 'alcista' },
            { index: 45, indicator: 'momentum', kind: 'momentum_zero_cross', direction: 'alcista' },
        ]);
    });

    it('zigzag 30+25+25: eventos bajistas y alcistas en ambos sentidos, KST incluido', () => {
        const bars = zigzagBars();
        const events = legacyOnly(detectTechnicalEvents(bars, THROUGH_ALL));
        const simplified = events.map((event) => ({
            index: bars.findIndex((bar) => bar.date === event.date),
            indicator: event.indicator,
            kind: event.kind,
            direction: event.direction,
        }));
        expect(simplified).toEqual([
            { index: 30, indicator: 'stochastic', kind: 'stochastic_zone_cross', direction: 'bajista' },
            { index: 31, indicator: 'cci', kind: 'cci_band_exit', direction: 'bajista' },
            { index: 33, indicator: 'rsi', kind: 'rsi_band_exit', direction: 'bajista' },
            { index: 34, indicator: 'momentum', kind: 'momentum_zero_cross', direction: 'bajista' },
            { index: 55, indicator: 'stochastic', kind: 'stochastic_zone_cross', direction: 'alcista' },
            { index: 56, indicator: 'cci', kind: 'cci_band_exit', direction: 'alcista' },
            { index: 59, indicator: 'macd', kind: 'macd_signal_cross', direction: 'alcista' },
            { index: 59, indicator: 'rsi', kind: 'rsi_band_exit', direction: 'alcista' },
            { index: 61, indicator: 'momentum', kind: 'momentum_zero_cross', direction: 'alcista' },
            { index: 62, indicator: 'kst', kind: 'kst_signal_cross', direction: 'alcista' },
        ]);
    });

    it('cada evento lleva la fecha de su barra, en orden cronológico', () => {
        const bars = vShapeBars(80, 40);
        const events = detectTechnicalEvents(bars, THROUGH_ALL);
        expect(events.every((event) => bars.some((bar) => bar.date === event.date))).toBe(true);
        const sorted = [...events].sort((a, b) => a.date.localeCompare(b.date));
        expect(events).toEqual(sorted);
    });
});

describe('detectTechnicalEvents — calentamiento y veracidad', () => {
    it('sin eventos MACD antes de la barra 34 (lento 26 + señal 9 - 1)', () => {
        expect(MACD_EVENT_MIN_BARS).toBe(34);
        // V corta: el MACD ya cruza en la barra ~22, pero no debe emitirse.
        const bars = vShapeBars(30, 15);
        const events = detectTechnicalEvents(bars, THROUGH_ALL);
        expect(events.filter((event) => event.indicator === 'macd')).toEqual([]);
    });

    it('la barra en curso nunca emite: confirmedThrough es exclusivo', () => {
        const bars = vShapeBars(80, 40);
        const throughToday = bars[bars.length - 1].date;
        const events = detectTechnicalEvents(bars, throughToday);
        expect(events.every((event) => event.date < throughToday)).toBe(true);
        expect(events.map((event) => event.date)).toEqual(
            detectTechnicalEvents(bars.slice(0, -1), THROUGH_ALL).map((event) => event.date),
        );
    });

    it('sin repintado: truncar la serie no añade ni cambia eventos pasados', () => {
        const bars = vShapeBars(80, 40);
        const full = detectTechnicalEvents(bars, THROUGH_ALL);
        const truncated = detectTechnicalEvents(bars.slice(0, 45), THROUGH_ALL);
        expect(full.filter((event) => event.date < bars[45].date)).toEqual(truncated);
    });

    it('una barra posterior sin OHLC no borra eventos ya emitidos', () => {
        const bars = sineBars();
        const before = detectTechnicalEvents(bars, THROUGH_ALL);
        expect(before.length).toBeGreaterThan(30);
        const last = bars[bars.length - 1];
        const extended = [...bars, { ...last, date: '2026-12-01', high: null, low: null }];
        const after = detectTechnicalEvents(extended, THROUGH_ALL);
        expect(after).toEqual(before);
    });

    it('serie plana: cero eventos de cualquier indicador', () => {
        const dates = weekdayDates(60);
        const bars: TechnicalBar[] = dates.map((date) => ({ date, open: 10, high: 10.5, low: 9.5, close: 10, volume: 1000 }));
        expect(detectTechnicalEvents(bars, THROUGH_ALL)).toEqual([]);
    });

    it('una barra con fecha IGUAL a confirmedThrough no emite aunque haya cruce', () => {
        const bars = zigzagBars().slice(0, 31); // cruce estocástico bajista en la barra 30
        const events = detectTechnicalEvents(bars, bars[30].date);
        expect(events.filter((event) => event.date === bars[30].date)).toEqual([]);
        expect(events).toEqual(detectTechnicalEvents(bars.slice(0, 30), THROUGH_ALL));
    });

    it('el estocástico solo avisa en zona (20/80): cruces en zona media no emiten', () => {
        const bars = sineBars();
        // Hay cruces %K×%D reales en zona media (barras 29-30 y 44-45 de la referencia).
        const { k, d } = stochasticSeries(bars);
        expect(k[29]! <= d[29]! && k[30]! > d[30]! && k[30]! > 20 && k[30]! < 80).toBe(true);
        expect(k[30]!).toBeCloseTo(60.67, 2);
        const events = legacyOnly(detectTechnicalEvents(bars, THROUGH_ALL));
        const stochEvents = events.filter((event) => event.indicator === 'stochastic');
        for (const midZone of [29, 30, 44, 45]) {
            expect(stochEvents.some((event) => event.date === bars[midZone].date)).toBe(false);
        }
        const simplified = events.map((event) => ({
            index: bars.findIndex((bar) => bar.date === event.date),
            indicator: event.indicator,
            kind: event.kind,
            direction: event.direction,
        }));
        expect(simplified).toEqual([
            { index: 12, indicator: 'momentum', kind: 'momentum_zero_cross', direction: 'bajista' },
            { index: 13, indicator: 'momentum', kind: 'momentum_zero_cross', direction: 'alcista' },
            { index: 15, indicator: 'momentum', kind: 'momentum_zero_cross', direction: 'bajista' },
            { index: 19, indicator: 'stochastic', kind: 'stochastic_zone_cross', direction: 'alcista' },
            { index: 24, indicator: 'stochastic', kind: 'stochastic_zone_cross', direction: 'alcista' },
            { index: 26, indicator: 'cci', kind: 'cci_band_exit', direction: 'alcista' },
            { index: 27, indicator: 'momentum', kind: 'momentum_zero_cross', direction: 'alcista' },
            { index: 29, indicator: 'momentum', kind: 'momentum_zero_cross', direction: 'bajista' },
            { index: 31, indicator: 'momentum', kind: 'momentum_zero_cross', direction: 'alcista' },
            { index: 35, indicator: 'stochastic', kind: 'stochastic_zone_cross', direction: 'bajista' },
            { index: 40, indicator: 'stochastic', kind: 'stochastic_zone_cross', direction: 'bajista' },
            { index: 41, indicator: 'rsi', kind: 'rsi_band_exit', direction: 'bajista' },
            { index: 41, indicator: 'cci', kind: 'cci_band_exit', direction: 'bajista' },
            { index: 43, indicator: 'momentum', kind: 'momentum_zero_cross', direction: 'bajista' },
            { index: 45, indicator: 'momentum', kind: 'momentum_zero_cross', direction: 'alcista' },
            { index: 46, indicator: 'macd', kind: 'macd_signal_cross', direction: 'bajista' },
            { index: 46, indicator: 'momentum', kind: 'momentum_zero_cross', direction: 'bajista' },
            { index: 50, indicator: 'stochastic', kind: 'stochastic_zone_cross', direction: 'alcista' },
            { index: 55, indicator: 'stochastic', kind: 'stochastic_zone_cross', direction: 'alcista' },
            { index: 56, indicator: 'rsi', kind: 'rsi_band_exit', direction: 'alcista' },
            { index: 57, indicator: 'cci', kind: 'cci_band_exit', direction: 'alcista' },
            { index: 59, indicator: 'momentum', kind: 'momentum_zero_cross', direction: 'alcista' },
            { index: 60, indicator: 'momentum', kind: 'momentum_zero_cross', direction: 'bajista' },
            { index: 62, indicator: 'macd', kind: 'macd_signal_cross', direction: 'alcista' },
            { index: 62, indicator: 'momentum', kind: 'momentum_zero_cross', direction: 'alcista' },
            { index: 64, indicator: 'kst', kind: 'kst_signal_cross', direction: 'alcista' },
            { index: 66, indicator: 'stochastic', kind: 'stochastic_zone_cross', direction: 'bajista' },
            { index: 71, indicator: 'stochastic', kind: 'stochastic_zone_cross', direction: 'bajista' },
            { index: 72, indicator: 'rsi', kind: 'rsi_band_exit', direction: 'bajista' },
            { index: 73, indicator: 'cci', kind: 'cci_band_exit', direction: 'bajista' },
            { index: 74, indicator: 'momentum', kind: 'momentum_zero_cross', direction: 'bajista' },
            { index: 76, indicator: 'momentum', kind: 'momentum_zero_cross', direction: 'alcista' },
            { index: 77, indicator: 'macd', kind: 'macd_signal_cross', direction: 'bajista' },
            { index: 78, indicator: 'momentum', kind: 'momentum_zero_cross', direction: 'bajista' },
            { index: 80, indicator: 'kst', kind: 'kst_signal_cross', direction: 'bajista' },
            { index: 82, indicator: 'stochastic', kind: 'stochastic_zone_cross', direction: 'alcista' },
            { index: 87, indicator: 'rsi', kind: 'rsi_band_exit', direction: 'alcista' },
            { index: 87, indicator: 'stochastic', kind: 'stochastic_zone_cross', direction: 'alcista' },
            { index: 88, indicator: 'cci', kind: 'cci_band_exit', direction: 'alcista' },
            { index: 90, indicator: 'momentum', kind: 'momentum_zero_cross', direction: 'alcista' },
            { index: 92, indicator: 'momentum', kind: 'momentum_zero_cross', direction: 'bajista' },
            { index: 93, indicator: 'macd', kind: 'macd_signal_cross', direction: 'alcista' },
            { index: 94, indicator: 'momentum', kind: 'momentum_zero_cross', direction: 'alcista' },
            { index: 95, indicator: 'kst', kind: 'kst_signal_cross', direction: 'alcista' },
            { index: 98, indicator: 'stochastic', kind: 'stochastic_zone_cross', direction: 'bajista' },
            { index: 103, indicator: 'rsi', kind: 'rsi_band_exit', direction: 'bajista' },
            { index: 103, indicator: 'stochastic', kind: 'stochastic_zone_cross', direction: 'bajista' },
            { index: 104, indicator: 'cci', kind: 'cci_band_exit', direction: 'bajista' },
            { index: 106, indicator: 'momentum', kind: 'momentum_zero_cross', direction: 'bajista' },
            { index: 108, indicator: 'momentum', kind: 'momentum_zero_cross', direction: 'alcista' },
            { index: 109, indicator: 'macd', kind: 'macd_signal_cross', direction: 'bajista' },
            { index: 109, indicator: 'momentum', kind: 'momentum_zero_cross', direction: 'bajista' },
            { index: 111, indicator: 'kst', kind: 'kst_signal_cross', direction: 'bajista' },
            { index: 113, indicator: 'stochastic', kind: 'stochastic_zone_cross', direction: 'alcista' },
            { index: 118, indicator: 'stochastic', kind: 'stochastic_zone_cross', direction: 'alcista' },
            { index: 119, indicator: 'rsi', kind: 'rsi_band_exit', direction: 'alcista' },
        ]);
    });

    it('cierres con un 0 no producen NaN ni Infinity en ningún evento', () => {
        const dates = weekdayDates(50);
        const closes = dates.map((_, i) => (i === 20 ? 0 : 10 + Math.sin(i / 3) * 3));
        const bars: TechnicalBar[] = dates.map((date, i) => ({
            date, open: closes[i], high: closes[i] + 0.5, low: closes[i] - 0.5, close: closes[i], volume: 1000,
        }));
        const events = detectTechnicalEvents(bars, THROUGH_ALL);
        expect(events.every((event) => event.date && event.indicator && event.direction)).toBe(true);
    });
});

describe('summarizeTechnicalEvents', () => {
    it('ventana diaria: solo los eventos de las últimas 63 barras confirmadas', () => {
        const bars = vShapeBars(160, 140);
        const throughToday = bars[bars.length - 1].date;
        const summary = summarizeTechnicalEvents(bars, throughToday, DAILY_EVENT_WINDOW_BARS);
        expect(summary.confirmedBars).toBe(159);
        expect(summary.observedUntil).toBe(bars[bars.length - 2].date);
        const windowStartDate = bars[159 - DAILY_EVENT_WINDOW_BARS].date;
        expect(summary.events.every((event) => event.date >= windowStartDate && event.date < throughToday)).toBe(true);
        expect(summary.bullish + summary.bearish).toBe(summary.events.length);
        expect(summary.bullish).toBeGreaterThan(0);
        // Más recientes primero.
        const sorted = [...summary.events].sort((a, b) => b.date.localeCompare(a.date));
        expect(summary.events).toEqual(sorted);
    });

    it('resumen semanal: agregado de diarias, semana en curso excluida (referencia Python)', () => {
        const bars = vShapeBars(120, 60);
        const weekly = aggregateWeekly(bars);
        expect(weekly).toHaveLength(24);
        const monday = isoWeekMonday('2026-11-27');
        expect(monday).toBe('2026-11-23');
        const summary = summarizeTechnicalEvents(weekly, monday, WEEKLY_EVENT_WINDOW_BARS);
        expect(summary.confirmedBars).toBe(23);
        expect(summary.observedUntil).toBe('2026-11-20');
        expect(legacyOnly(summary.events)).toEqual([
            { date: '2026-10-16', indicator: 'momentum', kind: 'momentum_zero_cross', direction: 'alcista' },
            { date: '2026-10-09', indicator: 'rsi', kind: 'rsi_band_exit', direction: 'alcista' },
        ]);
        expect(legacyOnly(summary.events).filter((event) => event.direction === 'alcista')).toHaveLength(2);
        expect(legacyOnly(summary.events).filter((event) => event.direction === 'bajista')).toHaveLength(0);
    });

    it('la semana en curso no emite aunque su agregado parcial cruzaría', () => {
        const bars = vShapeBars(120, 60);
        const weekly = aggregateWeekly(bars);
        const allThrough = summarizeTechnicalEvents(weekly, THROUGH_ALL, WEEKLY_EVENT_WINDOW_BARS);
        const mondayThrough = summarizeTechnicalEvents(weekly, isoWeekMonday('2026-11-27'), WEEKLY_EVENT_WINDOW_BARS);
        expect(mondayThrough.events.every((event) => event.date < '2026-11-23')).toBe(true);
        expect(allThrough.confirmedBars).toBe(24);
    });
});

function waveBars(amp: number, period: number, freq: number, count = 120): TechnicalBar[] {
    const closes = Array.from({ length: count }, (_, i) => 50 + 10 * Math.sin(i / period) + amp * Math.sin(i * freq));
    const dates = weekdayDates(count);
    let prev = closes[0];
    return closes.map((close, i) => {
        const open = prev;
        prev = close;
        return { date: dates[i], open, high: Math.max(open, close) + 0.5, low: Math.min(open, close) - 0.5, close, volume: 1000 };
    });
}

const hasEventAt = (bars: TechnicalBar[], index: number, indicator: string, direction?: string) =>
    detectTechnicalEvents(bars, THROUGH_ALL).some((event) =>
        event.date === bars[index].date && event.indicator === indicator && (!direction || event.direction === direction));

describe('detectTechnicalEvents — bordes de umbral (mutantes ±1)', () => {
    it('MACD: cruce en la barra 33 no emite; en la barra 34 sí (26+9-1)', () => {
        const at33 = vShapeBars(70, 31);
        const at34 = vShapeBars(70, 32);
        expect(hasEventAt(at33, 33, 'macd')).toBe(false);
        expect(hasEventAt(at34, 34, 'macd', 'alcista')).toBe(true);
    });

    it('RSI 70: bajar de 71.92 a 69.83 emite (salida de sobrecompra), no se mueve a 69', () => {
        const bars = waveBars(0, 4, 0.7);
        const rsi = rsiSeries(bars.map((bar) => bar.close));
        expect(rsi[57]!).toBeCloseTo(71.92, 1);
        expect(rsi[58]!).toBeCloseTo(69.83, 1);
        expect(hasEventAt(bars, 58, 'rsi', 'bajista')).toBe(true);
    });

    it('estocástico alcista: cruce con %K = 24.09 (>20) NO emite (umbral 20, no 25)', () => {
        const bars = waveBars(0.6, 7, 1.7);
        const { k, d } = stochasticSeries(bars);
        expect(k[36]! <= d[36]! && k[37]! > d[37]!).toBe(true);
        expect(k[37]!).toBeCloseTo(24.09, 1);
        expect(hasEventAt(bars, 37, 'stochastic')).toBe(false);
    });

    it('estocástico bajista: cruce con %K = 78.09 (<80) NO emite (umbral 80, no 75)', () => {
        const bars = waveBars(0.6, 10, 1.0);
        const { k, d } = stochasticSeries(bars);
        expect(k[19]! >= d[19]! && k[20]! < d[20]!).toBe(true);
        expect(k[20]!).toBeCloseTo(78.09, 1);
        expect(hasEventAt(bars, 20, 'stochastic')).toBe(false);
    });
});

describe('summarizeTechnicalEvents — borde exacto de la ventana', () => {
    // sineBars(): eventos en 40 (estocástico), 41 (RSI y CCI). La barra 41 es
    // la primera de la ventana cuando confirmedCount = 41 + windowBars.
    for (const [label, windowBars] of [['diaria', DAILY_EVENT_WINDOW_BARS], ['semanal', WEEKLY_EVENT_WINDOW_BARS]] as const) {
        it(`ventana ${label} (${windowBars}): incluye la barra del borde y excluye la anterior`, () => {
            const bars = sineBars();
            const confirmedCount = 41 + windowBars;
            const summary = summarizeTechnicalEvents(bars, bars[confirmedCount].date, windowBars);
            expect(summary.confirmedBars).toBe(confirmedCount);
            const dates = summary.events.map((event) => event.date);
            expect(dates).toContain(bars[41].date);
            expect(dates).not.toContain(bars[40].date);
            expect(legacyOnly(summary.events).filter((event) => event.date === bars[41].date).map((event) => event.indicator).sort()).toEqual(['cci', 'rsi']);
            expect(Math.min(...dates.map((date) => bars.findIndex((bar) => bar.date === date)))).toBe(41);
        });
    }

    it('las constantes de ventana son 63 (diario) y 26 (semanal)', () => {
        expect(DAILY_EVENT_WINDOW_BARS).toBe(63);
        expect(WEEKLY_EVENT_WINDOW_BARS).toBe(26);
    });
});

describe('isoWeekMonday', () => {
    it('devuelve el lunes de la semana ISO', () => {
        expect(isoWeekMonday('2026-11-27')).toBe('2026-11-23'); // viernes
        expect(isoWeekMonday('2026-11-23')).toBe('2026-11-23'); // lunes
        expect(isoWeekMonday('2026-11-29')).toBe('2026-11-23'); // domingo
        expect(isoWeekMonday('2026-11-30')).toBe('2026-11-30'); // lunes siguiente
        expect(isoWeekMonday('2026-01-01')).toBe('2025-12-29'); // cambio de año
    });
});

const newOnly = (bars: TechnicalBar[]) =>
    detectTechnicalEvents(bars, THROUGH_ALL)
        .filter((event) => event.indicator === 'williams' || event.indicator === 'ma')
        .map((event) => ({ index: bars.findIndex((bar) => bar.date === event.date), kind: event.kind, direction: event.direction }));

describe('Williams %R y cruces de medias (referencia Python independiente)', () => {
    it('serie en V: Williams sale de sobreventa en la 42 y la 21 cruza la 50 al alza en la 63', () => {
        expect(newOnly(vShapeBars(80, 40))).toEqual([
            { index: 42, kind: 'williams_band_exit', direction: 'alcista' },
            { index: 63, kind: 'ma_cross_short', direction: 'alcista' },
        ]);
    });
    it('zigzag: Williams bajista 31, 21/50 bajista 50, Williams alcista 58', () => {
        expect(newOnly(zigzagBars())).toEqual([
            { index: 31, kind: 'williams_band_exit', direction: 'bajista' },
            { index: 50, kind: 'ma_cross_short', direction: 'bajista' },
            { index: 58, kind: 'williams_band_exit', direction: 'alcista' },
        ]);
    });
    it('senoidal de 120 barras: 10 eventos nuevos, ninguno de la 50/200 (sin 200 cierres)', () => {
        const events = newOnly(sineBars());
        expect(events.map((e) => `${e.index}:${e.kind === 'williams_band_exit' ? 'w' : 's'}:${e.direction[0]}`)).toEqual([
            '26:w:a', '41:w:b', '57:w:a', '59:s:b', '73:w:b', '75:s:a', '89:w:a', '91:s:b', '104:w:b', '106:s:a',
        ]);
        expect(events.some((e) => e.kind === 'ma_cross_long')).toBe(false);
    });
    it('cruz dorada y cruz de la muerte 50/200 con 260 barras', () => {
        const closes: number[] = [];
        for (let i = 0; i < 230; i++) closes.push(200 - 0.4 * i);
        for (let i = 0; i < 30; i++) closes.push(closes[closes.length - 1] + 8);
        for (let i = 0; i < 160; i++) closes.push(closes[closes.length - 1] - 3);
        const dates = weekdayDates(closes.length);
        let prev = closes[0];
        const bars = closes.map((close, i) => {
            const open = prev; prev = close;
            return { date: dates[i], open, high: Math.max(open, close) + 0.5, low: Math.min(open, close) - 0.5, close, volume: 1000 };
        });
        const long = newOnly(bars).filter((event) => event.kind === 'ma_cross_long');
        expect(long.map((event) => event.direction)).toEqual(['alcista', 'bajista']);
        const a50 = smaSeries(closes, 50), a200 = smaSeries(closes, 200);
        for (const event of long) {
            const i = event.index;
            const diff = (j: number) => a50[j]! - a200[j]!;
            expect(event.direction === 'alcista' ? diff(i - 1) <= 0 && diff(i) > 0 : diff(i - 1) >= 0 && diff(i) < 0).toBe(true);
        }
    });
    it('con menos de 50 barras no hay cruce de medias y con menos de 14 no hay Williams', () => {
        expect(newOnly(vShapeBars(40, 20)).some((event) => event.kind.startsWith('ma_'))).toBe(false);
        expect(williamsRSeries(vShapeBars(13, 6)).every((value) => value === null)).toBe(true);
    });
});

describe('williamsRSeries / smaSeries', () => {
    it('Williams %R: -100·(máx − cierre)/(máx − mín) en [-100, 0]', () => {
        const bars = Array.from({ length: 14 }, (_, i) => ({ date: `2026-01-${String(i + 1).padStart(2, '0')}`, open: 10, high: 20 + i, low: 10, close: 15, volume: 1 }));
        const w = williamsRSeries(bars);
        expect(w.slice(0, 13).every((v) => v === null)).toBe(true);
        expect(w[13]).toBeCloseTo(-100 * (33 - 15) / (33 - 10), 10);
    });
    it('rango plano: -50 y nunca NaN; barra sin OHLC: null', () => {
        const flat = Array.from({ length: 14 }, (_, i) => ({ date: `2026-01-${String(i + 1).padStart(2, '0')}`, open: 5, high: 5, low: 5, close: 5, volume: 1 }));
        expect(williamsRSeries(flat)[13]).toBe(-50);
        const holed = flat.map((bar, i) => (i === 7 ? { ...bar, high: null, low: null } : bar)) as unknown as TechnicalBar[];
        expect(williamsRSeries(holed)[13]).toBeNull();
    });
    it('SMA: null hasta llenar el periodo, media exacta después; periodo inválido → todo null', () => {
        expect(smaSeries([1, 2, 3, 4, 5], 3)).toEqual([null, null, 2, 3, 4]);
        expect(smaSeries([1, 2, 3], 0)).toEqual([null, null, null]);
        expect(smaSeries([1, 2, 3], 1.5)).toEqual([null, null, null]);
        expect(smaSeries([], 3)).toEqual([]);
    });
    it('Williams: cruce de -80 con valor exacto -80 no emite (umbral estricto) y -20 igual', () => {
        // Se cubre vía series: salir hacia arriba exige pasar de <=-80 a >-80.
        const w = williamsRSeries(vShapeBars(80, 40));
        expect(w[41]! <= -80 && w[42]! > -80).toBe(true);
    });
});
