import { describe, expect, it } from 'vitest';

import {
    headerPriceDiffers,
    headerPriceInChartUnit,
    reconcileChartWithHeader,
    type HeaderChartQuote,
} from '@/lib/market/header-chart-price';
import { dailyPivots, hasOHLC, preferCandlesticks } from '@/lib/market/technical';

// Serie diaria del snapshot (puede ir por detrás y venir de otra fuente
// que la cotización de cabecera: ese era el bug ASTS/BRK.B).
const bars = [
    { date: '2026-12-15', open: 100, high: 104, low: 99, close: 103, volume: 10 },
    { date: '2026-12-16', open: 103, high: 106, low: 101, close: 105, volume: 12 },
];
const regular: HeaderChartQuote = {
    price: 108.5, currency: 'USD', source: 'Yahoo Finance',
    timestamp: Date.parse('2026-12-17T18:39:00Z') / 1000,
    tradingDate: '2026-12-17', priceSession: 'regular',
    open: 106, high: 109, low: 105.5, metricsSession: '2026-12-17',
};

describe('reconcileChartWithHeader: sesión regular', () => {
    it('añade la vela de la sesión con el precio de cabecera si la serie va por detrás', () => {
        const out = reconcileChartWithHeader(bars, regular, 'USD');
        expect(out.mode).toBe('synced');
        expect(out.headerPrice).toBe(108.5);
        expect(out.bars).toHaveLength(3);
        expect(out.bars.at(-1)).toMatchObject({
            date: '2026-12-17', open: 106, high: 109, low: 105.5, close: 108.5,
        });
        // La serie original no se muta.
        expect(bars).toHaveLength(2);
    });

    it('actualiza el cierre de la última vela si ya es de esa sesión', () => {
        const stale = [...bars, { date: '2026-12-17', open: 106, high: 107, low: 105.5, close: 106.25, volume: 3 }];
        const out = reconcileChartWithHeader(stale, regular, 'USD');
        expect(out.mode).toBe('synced');
        expect(out.bars).toHaveLength(3);
        expect(out.bars.at(-1)).toMatchObject({ date: '2026-12-17', close: 108.5, high: 109, low: 105.5 });
    });

    it.each([
        ['sesión nueva', bars],
        ['barra del mismo día', [...bars, { date: '2026-12-17', open: 106, high: null, low: null, close: 107, volume: 3 }]],
    ] as const)('solo apertura fechada en %s no crea extremos ni velas', (_name, series) => {
        const out = reconcileChartWithHeader(series, { ...regular, high: null, low: null }, 'USD');
        expect(out.mode).toBe('synced');
        expect(out.bars.at(-1)).toMatchObject({ open: 106, high: null, low: null, close: 108.5 });
        expect(hasOHLC(out.bars.at(-1)!)).toBe(false);
        expect(preferCandlesticks(out.bars, false)).toBe(false);
        expect(dailyPivots(out.bars)).toEqual([]);
    });

    it.each([
        { high: 109, low: null, expected: { high: 109, low: null } },
        { high: null, low: 105.5, expected: { high: null, low: 105.5 } },
        { high: null, low: null, expected: { high: null, low: null } },
    ])('conserva solo el lado declarado: $expected', ({ high, low, expected }) => {
        const quote = { ...regular, high, low };
        const partial = [...bars, { date: '2026-12-17', open: null, high: null, low: null, close: 107, volume: null }];
        for (const series of [bars, partial]) {
            const out = reconcileChartWithHeader(series, quote, 'USD');
            expect(out.bars.at(-1)).toMatchObject({ ...expected, close: 108.5 });
        }
    });

    it('rechaza el extremo declarado que contradice una negociación observada, sin inventar un reemplazo', () => {
        const out = reconcileChartWithHeader(bars, { ...regular, open: 112 }, 'USD');
        expect(out.bars.at(-1)).toMatchObject({ open: 112, high: null, low: 105.5, close: 108.5 });
        const stale = [...bars, { date: '2026-12-17', open: 104, high: 107, low: 105.5, close: 106.25, volume: 3 }];
        const synced = reconcileChartWithHeader(stale, regular, 'USD');
        expect(synced.bars.at(-1)).toMatchObject({ open: 104, high: 109, low: null, close: 108.5 });
        const onlySaved = reconcileChartWithHeader(stale, { ...regular, high: null, low: null }, 'USD');
        expect(onlySaved.bars.at(-1)).toMatchObject({ high: null, low: null, close: 108.5 });
    });

    it('actualiza precio sin inventar ningún extremo si la barra y la cotización solo tienen cierre', () => {
        const partial = [...bars, { date: '2026-12-17', open: null, high: null, low: null, close: 107, volume: null }];
        const quote = { ...regular, open: null, high: null, low: null };
        expect(reconcileChartWithHeader(partial, quote, 'USD').bars.at(-1)).toMatchObject({
            open: null, high: null, low: null, close: 108.5,
        });
    });

    it('una vela ya declarada conserva sus extremos compatibles aunque la cotización no los repita', () => {
        const sameDay = [...bars, { date: '2026-12-17', open: 106, high: 109, low: 105.5, close: 107, volume: 3 }];
        const out = reconcileChartWithHeader(sameDay, { ...regular, high: null, low: null }, 'USD');
        expect(out.bars.at(-1)).toMatchObject({ open: 106, high: 109, low: 105.5, close: 108.5, volume: 3 });
        expect(preferCandlesticks(out.bars, false)).toBe(true);
    });

    it('sin métricas fechadas no inventa OHLC al añadir la sesión', () => {
        const out = reconcileChartWithHeader(bars, { ...regular, metricsSession: '2026-12-16' }, 'USD');
        expect(out.bars.at(-1)).toMatchObject({
            date: '2026-12-17', open: null, high: null, low: null, close: 108.5,
        });
    });

    it('convierte la subunidad declarada (GBX) a la unidad del gráfico (GBP)', () => {
        const out = reconcileChartWithHeader(bars, { ...regular, price: 10850, open: 10600, high: 10900, low: 10550, currency: 'GBX' }, 'GBP');
        expect(out.mode).toBe('synced');
        expect(out.headerPrice).toBe(108.5);
        expect(out.bars.at(-1)).toMatchObject({ open: 106, high: 109, low: 105.5, close: 108.5 });
    });
});

describe('reconcileChartWithHeader: sesiones extendidas', () => {
    it.each(['pre', 'post', 'overnight'] as const)(
        '%s no pisa el cierre diario y se declara aparte',
        (priceSession) => {
            const out = reconcileChartWithHeader(bars, { ...regular, priceSession }, 'USD');
            expect(out.mode).toBe('extended');
            expect(out.headerPrice).toBe(108.5);
            expect(out.bars).toEqual(bars);
        },
    );
});

describe('reconcileChartWithHeader: cotización no utilizable', () => {
    it.each([
        ['sin cotización', null],
        ['precio inválido', { ...regular, price: 0 }],
        ['sin hora', { ...regular, timestamp: null }],
        ['fecha imposible', { ...regular, tradingDate: '2026-02-31' }],
        ['otra divisa', { ...regular, currency: 'EUR' }],
        ['sesión desconocida', { ...regular, priceSession: 'cerrado' }],
        ['más vieja que la serie', { ...regular, tradingDate: '2026-12-15' }],
    ] as const)('%s: serie intacta', (_name, quote) => {
        const out = reconcileChartWithHeader(bars, quote, 'USD');
        expect(out.mode).toBe('none');
        expect(out.bars).toEqual(bars);
    });

    it('sin serie no fabrica un gráfico de un punto', () => {
        expect(reconcileChartWithHeader([], regular, 'USD').mode).toBe('none');
    });
});

describe('headerPriceInChartUnit / headerPriceDiffers', () => {
    it('convierte y valida igual que la reconciliación', () => {
        expect(headerPriceInChartUnit({ ...regular, price: 10850, currency: 'GBp' }, 'GBP')).toBe(108.5);
        expect(headerPriceInChartUnit({ ...regular, currency: 'EUR' }, 'USD')).toBeNull();
        expect(headerPriceInChartUnit(null, 'USD')).toBeNull();
    });

    it('solo difiere a precisión visible', () => {
        expect(headerPriceDiffers(108.5, 105)).toBe(true);
        expect(headerPriceDiffers(108.5, 108.504)).toBe(false);
        expect(headerPriceDiffers(null, 105)).toBe(false);
        expect(headerPriceDiffers(108.5, null)).toBe(false);
    });
});
