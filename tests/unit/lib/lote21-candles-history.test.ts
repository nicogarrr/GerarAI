/**
 * Lote 21 de cobertura frontend: market/candles (5% medido en main) y
 * portfolio-history (24% medido). Honestidad de datos: OHLC incompleto no
 * entra en las velas, volumen desconocido no es 0, y una serie de cartera
 * con retornos inconsistentes no se puentea jamas.
 */
import { describe, expect, it } from 'vitest';

import {
    summarizeCandles, toCandleRows, toCandlestickData, toVolumeData, TRADINGVIEW_URL,
    type MarketHistoryPoint,
} from '@/lib/market/candles';
import {
    qualifiedHistoricalMetrics, verifiedPortfolioHistory,
    type PortfolioSnapshotPoint,
} from '@/lib/portfolio-history';

const pt = (over: Partial<MarketHistoryPoint>): MarketHistoryPoint => ({
    date: '2026-01-05', open: 10, high: 11, low: 9, close: 10.5, volume: 1000, ...over,
} as MarketHistoryPoint);

describe('market/candles: solo sesiones con OHLC completo, ordenadas y sin duplicar', () => {
    it('licencia: el enlace de atribucion a TradingView existe', () => {
        expect(TRADINGVIEW_URL).toBe('https://www.tradingview.com/');
    });
    it('descarta OHLC incompleto/no finito y fechas que no son YYYY-MM-DD', () => {
        const rows = toCandleRows([
            pt({}), pt({ date: '05/01/2026' }), pt({ date: '2026-01-06', open: null }),
            pt({ date: '2026-01-07', high: Number.NaN }), pt({ date: '2026-01-08', low: undefined }),
            pt({ date: '2026-01-09', close: Number.POSITIVE_INFINITY }),
        ] as MarketHistoryPoint[]);
        expect(rows).toHaveLength(1);
        expect(rows[0].time).toBe('2026-01-05');
    });
    it('ordena ascendente y la ultima ocurrencia de una fecha gana', () => {
        const rows = toCandleRows([
            pt({ date: '2026-01-06', close: 20 }),
            pt({ date: '2026-01-05', close: 10 }),
            pt({ date: '2026-01-06', close: 21 }),
        ]);
        expect(rows.map((r) => [r.time, r.close])).toEqual([['2026-01-05', 10], ['2026-01-06', 21]]);
    });
    it('volumen null/desconocido/no finito queda null, nunca 0 fabricado', () => {
        const rows = toCandleRows([
            pt({ volume: null }), pt({ date: '2026-01-06', volume: undefined }),
            pt({ date: '2026-01-07', volume: Number.NaN }),
        ] as MarketHistoryPoint[]);
        expect(rows.map((r) => r.volume)).toEqual([null, null, null]);
    });
    it('toCandlestickData quita el volumen; toVolumeData omite los null y colorea por vela', () => {
        const rows = toCandleRows([
            pt({ date: '2026-01-05', open: 10, close: 11, volume: 500 }),
            pt({ date: '2026-01-06', open: 11, close: 10, volume: 700 }),
            pt({ date: '2026-01-07', open: 10, close: 10, volume: null }),
        ]);
        expect(toCandlestickData(rows)).toEqual([
            { time: '2026-01-05', open: 10, high: 11, low: 9, close: 11 },
            { time: '2026-01-06', open: 11, high: 11, low: 9, close: 10 },
            { time: '2026-01-07', open: 10, high: 11, low: 9, close: 10 },
        ]);
        // Igualdad cierre=apertura cuenta como alcista.
        expect(toVolumeData(rows, { up: 'verde', down: 'rojo' })).toEqual([
            { time: '2026-01-05', value: 500, color: 'verde' },
            { time: '2026-01-06', value: 700, color: 'rojo' },
        ]);
    });
    it('summarizeCandles: null sin velas; cambio en % sobre |base| y null si la base es 0', () => {
        expect(summarizeCandles([])).toBeNull();
        const rows = toCandleRows([
            pt({ date: '2026-01-05', open: 10, high: 12, low: 8, close: 10, volume: 100 }),
            pt({ date: '2026-01-06', open: 10, high: 15, low: 9, close: 15, volume: null }),
        ]);
        const s = summarizeCandles(rows);
        expect(s).toMatchObject({
            count: 2, firstTime: '2026-01-05', lastTime: '2026-01-06', lastClose: 15,
            change: 5, changePercent: 50, rangeHigh: 15, rangeLow: 8, knownVolumeSessions: 1,
        });
        const zero = summarizeCandles(toCandleRows([pt({ open: 0, high: 1, low: 0, close: 0 })]));
        expect(zero?.changePercent).toBeNull();
    });
});

const snap = (date: string, total: number, daily: number | null, twr: number | null,
    over: Partial<PortfolioSnapshotPoint> = {}): PortfolioSnapshotPoint => ({
    snapshot_date: date, base_currency: 'EUR', pricing_coverage: 1,
    total_value_base: total, net_external_flow_base: 0,
    daily_return: daily, cumulative_twr: twr, ...over,
} as PortfolioSnapshotPoint);

describe('portfolio-history: solo una serie continua, completa y con retornos cuadrados', () => {
    it('serie consistente: devuelve fechas/nav/retornos y el TWR final', () => {
        const rows = [
            snap('2026-01-05', 100, 0, 0),
            snap('2026-01-06', 101, 0.01, 0.01),
            snap('2026-01-07', 103.02, 0.02, 0.0302),
        ];
        const h = verifiedPortfolioHistory([rows[2], rows[0], rows[1]], 'EUR'); // llega desordenada
        expect(h).toMatchObject({
            dates: ['2026-01-05', '2026-01-06', '2026-01-07'],
            nav: [100, 101, 103.02], start_date: '2026-01-05', end_date: '2026-01-07',
            rebuild_reset_date: null,
        });
        expect(h!.twr).toBeCloseTo(0.0302, 12);
    });
    it('fecha duplicada: undefined, sin intentar salvar nada', () => {
        const rows = [snap('2026-01-05', 100, 0, 0), snap('2026-01-05', 100, 0, 0)];
        expect(verifiedPortfolioHistory(rows, 'EUR')).toBeUndefined();
    });
    it('foto final incompleta: se muestra el tramo verificado previo, sin puentear', () => {
        const rows = [
            snap('2026-01-05', 100, 0, 0),
            snap('2026-01-06', 101, 0.01, 0.01),
            snap('2026-01-07', 50, 0.02, 0.03, { pricing_coverage: 0.5 }), // cobertura incompleta: corta
        ];
        const h = verifiedPortfolioHistory(rows, 'EUR');
        expect(h?.dates).toEqual(['2026-01-05', '2026-01-06']);
        expect(h?.end_date).toBe('2026-01-06');
        expect(h?.truncated_before).toBe(true);
        // Otra moneda: todo corta.
        expect(verifiedPortfolioHistory(rows.slice(0, 2), 'USD')).toBeUndefined();
    });
    it('identifica un corte previo sin puentearlo, no confunde el fin de semana con un hueco', () => {
        const suffix = [snap('2026-01-09', 100, 0, 0), snap('2026-01-12', 101, 0.01, 0.01)];
        const continuous = verifiedPortfolioHistory(suffix, 'EUR');
        expect(continuous?.truncated_before).toBe(false);
        const partial = verifiedPortfolioHistory([
            snap('2026-01-07', 102, 0, 0), snap('2026-01-08', 40, 0, 0, { pricing_coverage: 0.5 }), ...suffix,
        ], 'EUR');
        expect(partial).toEqual({ ...continuous, truncated_before: true });
    });
    it('un retorno que no cuadra con los valores corta la serie (no se puentea)', () => {
        const rows = [
            snap('2026-01-05', 100, 0, 0),
            snap('2026-01-06', 101, 0.05, 0.05), // +5 % declarado pero el valor subio +1 %
            snap('2026-01-07', 102, 0.0099, 0.0599),
        ];
        // La serie valida queda solo [05] (o el sufijo tras el corte): < 2 puntos.
        expect(verifiedPortfolioHistory(rows, 'EUR')).toBeUndefined();
    });
    it('TWR acumulado incoherente tambien corta', () => {
        const rows = [
            snap('2026-01-05', 100, 0, 0),
            snap('2026-01-06', 101, 0.01, 0.02), // twr deberia ser 0.01
        ];
        expect(verifiedPortfolioHistory(rows, 'EUR')).toBeUndefined();
    });
    it('reconstruccion (twr_rebuild): la base nueva reinicia la serie y queda marcada', () => {
        const rows = [
            snap('2026-01-05', 100, 0, 0),
            snap('2026-01-06', 999, 0, 0, { metadata: { twr_base_after_scope_change: true } }),
            snap('2026-01-07', 1008.99, 0.01, 0.01),
        ];
        const h = verifiedPortfolioHistory(rows, 'EUR');
        expect(h?.dates).toEqual(['2026-01-06', '2026-01-07']);
        expect(h?.rebuild_reset_date).toBe('2026-01-06');
        expect(h?.truncated_before).toBe(false);
    });
    it('foto base real (retornos null, como la emite el backend) es el primer punto', () => {
        // Base + una foto con retorno cuadrado: dos puntos reales, un retorno.
        const rows = [snap('2026-01-05', 100, null, null), snap('2026-01-06', 101, 0.01, 0.01)];
        const h = verifiedPortfolioHistory(rows, 'EUR');
        expect(h?.dates).toEqual(['2026-01-05', '2026-01-06']);
        expect(h?.nav).toEqual([100, 101]);
        expect(h?.daily_returns).toEqual([0.01]);
        expect(h?.twr).toBeCloseTo(0.01, 12);
        // La base sola, o dos bases, no dibujan nada.
        expect(verifiedPortfolioHistory([rows[0]], 'EUR')).toBeUndefined();
        expect(verifiedPortfolioHistory([rows[0], snap('2026-01-06', 101, null, null)], 'EUR')).toBeUndefined();
        // Retorno que no cuadra contra la base: no se puentea.
        expect(verifiedPortfolioHistory([rows[0], snap('2026-01-06', 150, 0.01, 0.01)], 'EUR')).toBeUndefined();
        // Base con cobertura parcial no arranca serie.
        expect(verifiedPortfolioHistory([
            snap('2026-01-05', 100, null, null, { pricing_coverage: 0.5 }), rows[1],
        ], 'EUR')).toBeUndefined();
    });
    it('base de reconstruccion null/null arranca en su fecha y queda marcada', () => {
        const rows = [
            snap('2026-01-05', 100, 0, 0),
            snap('2026-01-06', 999, null, null, { metadata: { twr_base_after_scope_change: true } }),
            snap('2026-01-07', 1008.99, 0.01, 0.01),
        ];
        const h = verifiedPortfolioHistory(rows, 'EUR');
        expect(h?.dates).toEqual(['2026-01-06', '2026-01-07']);
        expect(h?.rebuild_reset_date).toBe('2026-01-06');
        expect(h?.start_date).toBe('2026-01-06');
    });
    it('metricas historicas: solo valen si cuadran con la serie verificada', () => {
        const rows = [snap('2026-01-05', 100, 0, 0), snap('2026-01-06', 101, 0.01, 0.01)];
        const h = verifiedPortfolioHistory(rows, 'EUR')!;
        const ok = { n_observations: 2, cumulative_return: 0.01 };
        expect(qualifiedHistoricalMetrics(rows, h, ok)).toBe(ok);
        expect(qualifiedHistoricalMetrics(rows, h, { n_observations: 3, cumulative_return: 0.01 })).toBeNull();
        expect(qualifiedHistoricalMetrics(rows, h, { n_observations: 2, cumulative_return: 0.5 })).toBeNull();
        expect(qualifiedHistoricalMetrics(rows, h, { n_observations: 2, cumulative_return: null })).toBeNull();
        expect(qualifiedHistoricalMetrics(rows, undefined, ok)).toBeNull();
        expect(qualifiedHistoricalMetrics(rows, h, null)).toBeNull();
        // Una fila extra sin retorno no descuadra (se excluye del recuento),
        // pero una CON retorno que la metrica no vio si.
        expect(qualifiedHistoricalMetrics([...rows, snap('2026-01-07', 102, null, null)], h, ok)).toBe(ok);
        expect(qualifiedHistoricalMetrics([...rows, snap('2026-01-07', 102, 0.01, 0.02)], h, ok)).toBeNull();
    });
});
