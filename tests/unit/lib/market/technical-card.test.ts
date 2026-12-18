import { describe, expect, it } from 'vitest';
import { MACD_BARS_NEEDED, MIN_CLOSED_BARS_FOR_SIGNALS, buildTechnicalCard, technicalBalanceOf, technicalContradiction, technicalEventKey } from '@/lib/market/technical-card';
import type { TechnicalBar } from '@/lib/market/technical';

/**
 * Esperados congelados de la transcripción Python independiente
 * (/tmp/w/genref_events.py durante la revisión): series senoidal (120 barras)
 * y V invertida (80 barras), fechas laborables que acaban el 2026-11-27.
 */
function weekdayDates(count: number): string[] {
    const dates: string[] = [];
    const cursor = new Date(Date.UTC(2026, 10, 27));
    while (dates.length < count) {
        if (cursor.getUTCDay() !== 0 && cursor.getUTCDay() !== 6) dates.unshift(cursor.toISOString().slice(0, 10));
        cursor.setUTCDate(cursor.getUTCDate() - 1);
    }
    return dates;
}
function toBars(closes: number[]): TechnicalBar[] {
    const dates = weekdayDates(closes.length);
    let prev = closes[0];
    return closes.map((close, i) => {
        const open = prev;
        prev = close;
        return { date: dates[i], open, high: Math.max(open, close) + 0.5, low: Math.min(open, close) - 0.5, close, volume: 1000 };
    });
}
const sine = () => toBars(Array.from({ length: 120 }, (_, i) => 50 + 10 * Math.sin(i / 5) + 3 * Math.sin(i)));
const invertedV = () => toBars([
    ...Array.from({ length: 40 }, (_, i) => 100 + i),
    ...Array.from({ length: 40 }, (_, i) => 100 + 40 - (i + 1)),
]);

describe('buildTechnicalCard', () => {
    it('diario con todas las velas cerradas: 44 señales (22/22) en las últimas 63 sesiones, equilibrio', () => {
        const { daily } = buildTechnicalCard(sine(), '2026-11-28');
        expect(daily.state).toBe('ok');
        expect(daily.summary.confirmedBars).toBe(120);
        expect(daily.summary.events).toHaveLength(44);
        expect([daily.summary.bullish, daily.summary.bearish]).toEqual([22, 22]);
        expect(daily.balance).toBe('even');
        expect(daily.summary.events[0].date).toBe('2026-11-27');
        expect(daily.summary.observedUntil).toBe('2026-11-27');
    });

    it('la vela de hoy no emite: la última señal pasa a ser la de ayer (estocástico alcista, barra 118)', () => {
        const bars = sine();
        const { daily } = buildTechnicalCard(bars, '2026-11-27');
        expect(daily.summary.confirmedBars).toBe(119);
        expect(daily.summary.observedUntil).toBe(bars[118].date);
        expect(daily.summary.events.filter((event) => event.indicator === 'stochastic')[0]).toEqual({ date: bars[118].date, indicator: 'stochastic', kind: 'stochastic_zone_cross', direction: 'alcista' });
        expect(daily.summary.events.every((event) => event.date < '2026-11-27')).toBe(true);
    });

    it('semanal agregado de las diarias, semana en curso excluida: 4 señales de Momentum (2/2)', () => {
        const { weekly } = buildTechnicalCard(sine(), '2026-11-28');
        expect(weekly.summary.confirmedBars).toBe(23);
        expect(weekly.summary.observedUntil).toBe('2026-11-20');
        expect(weekly.summary.events.filter((event) => event.indicator === 'momentum').map((event) => [event.date, event.indicator, event.direction])).toEqual([
            ['2026-11-20', 'momentum', 'bajista'],
            ['2026-10-30', 'momentum', 'alcista'],
            ['2026-10-09', 'momentum', 'bajista'],
            ['2026-09-18', 'momentum', 'alcista'],
        ]);
        
    });

    it('predominio: V invertida = solo bajistas (7: 5 originales + Williams y cruce 21/50), balance bajista', () => {
        const { daily } = buildTechnicalCard(invertedV(), '2026-11-28');
        expect([daily.summary.bullish, daily.summary.bearish]).toEqual([0, 7]);
        expect(daily.balance).toBe('bearish');
    });

    it('sin señales con datos suficientes = none (no se confunde con sin datos)', () => {
        const flat = toBars(Array.from({ length: 60 }, () => 10));
        const { daily } = buildTechnicalCard(flat, '2026-11-28');
        expect(daily.state).toBe('ok');
        expect(daily.balance).toBe('none');
        expect(daily.summary.events).toEqual([]);
    });

    it('pocas velas cerradas: no-data (N/D), nunca "0 señales"', () => {
        const { daily, weekly } = buildTechnicalCard(sine().slice(0, MIN_CLOSED_BARS_FOR_SIGNALS - 1), '2026-11-28');
        expect(daily.state).toBe('no-data');
        expect(weekly.state).toBe('no-data');
        expect(daily.balance).toBe('none');
        expect(daily.shortHistory).toBe(false);
        expect(weekly.shortHistory).toBe(false);
        const exact = buildTechnicalCard(sine().slice(0, MIN_CLOSED_BARS_FOR_SIGNALS), '2026-11-28').daily;
        expect(exact.state).toBe('ok');
    });

    it('historial corto: avisa que el MACD aún no emite (34 velas cerradas) y deja de avisar con 35', () => {
        expect(MACD_BARS_NEEDED).toBe(35);
        expect(buildTechnicalCard(sine().slice(0, 34), '2026-11-28').daily.shortHistory).toBe(true);
        expect(buildTechnicalCard(sine().slice(0, 35), '2026-11-28').daily.shortHistory).toBe(false);
    });

    it('sin barras: no-data y sin fecha observada', () => {
        const { daily } = buildTechnicalCard([], '2026-11-28');
        expect(daily.state).toBe('no-data');
        expect(daily.summary.observedUntil).toBeNull();
    });
});

describe('windowUsed', () => {
    it('es min(ventana nominal, velas cerradas)', () => {
        expect(buildTechnicalCard(sine(), '2026-11-28').daily.windowUsed).toBe(63);
        expect(buildTechnicalCard(sine().slice(0, 40), '2026-11-28').daily.windowUsed).toBe(40);
        expect(buildTechnicalCard(sine().slice(0, 63), '2026-11-28').daily.windowUsed).toBe(63);
        expect(buildTechnicalCard(sine().slice(0, 62), '2026-11-28').daily.windowUsed).toBe(62);
        expect(buildTechnicalCard(sine(), '2026-11-28').weekly.windowUsed).toBe(23);
    });
});

describe('technicalEventKey', () => {
    it('cada tipo y dirección tiene su clave propia y distinta', () => {
        const kinds = ['macd_signal_cross', 'rsi_band_exit', 'stochastic_zone_cross', 'momentum_zero_cross', 'kst_signal_cross', 'cci_band_exit', 'williams_band_exit', 'ma_cross_short', 'ma_cross_long'] as const;
        const keys = kinds.flatMap((kind) => (['alcista', 'bajista'] as const).map((direction) => technicalEventKey({ kind, direction })));
        expect(new Set(keys).size).toBe(18);
    });
});

describe('technicalContradiction', () => {
    const view = (balance: 'bullish' | 'bearish' | 'even' | 'none', over: Record<string, unknown> = {}) => ({
        state: 'ok', balance, windowUsed: 63, shortHistory: false,
        summary: { bullish: balance === 'bullish' ? 5 : 1, bearish: balance === 'bearish' ? 6 : 2, events: [], confirmedBars: 120, windowBars: 63, observedUntil: '2026-11-27' },
        ...over,
    }) as never;

    it('diario y semanal opuestos: contradicción con recuentos y fechas', () => {
        const card = { daily: view('bearish'), weekly: view('bullish', { summary: { bullish: 4, bearish: 1, events: [], confirmedBars: 23, windowBars: 26, observedUntil: '2026-11-20' } }) } as never;
        expect(technicalContradiction(card)).toEqual({
            dailyBalance: 'bearish', weeklyBalance: 'bullish',
            dailyBullish: 1, dailyBearish: 6, weeklyBullish: 4, weeklyBearish: 1,
            dailyObservedUntil: '2026-11-27', weeklyObservedUntil: '2026-11-20',
        });
    });

    it('sin oposición o sin datos en un horizonte: null, sin ruido', () => {
        expect(technicalContradiction({ daily: view('bullish'), weekly: view('bullish') } as never)).toBeNull();
        expect(technicalContradiction({ daily: view('even'), weekly: view('bearish') } as never)).toBeNull();
        expect(technicalContradiction({ daily: view('bearish', { state: 'no-data' }), weekly: view('bullish') } as never)).toBeNull();
    });
});

describe('balance técnico: un margen de una señal no es predominio', () => {
    it('5-4 y 4-5 son equilibradas; el margen claro sí predomina', () => {
        expect(technicalBalanceOf({ bullish: 5, bearish: 4 })).toBe('even');
        expect(technicalBalanceOf({ bullish: 4, bearish: 5 })).toBe('even');
        expect(technicalBalanceOf({ bullish: 1, bearish: 0 })).toBe('even');
        expect(technicalBalanceOf({ bullish: 0, bearish: 0 })).toBe('none');
        expect(technicalBalanceOf({ bullish: 7, bearish: 2 })).toBe('bullish');
        expect(technicalBalanceOf({ bullish: 1, bearish: 6 })).toBe('bearish');
    });
});
