/**
 * Frescura/reconciliación de la ficha (auditoría 2026-12-16): cabecera en
 * premercado del 16-dic, gráfico hasta el 14-dic y OHLC en N/D. La regla
 * es general: métricas fechadas de la cotización o, si no, OHLC de la
 * última vela con su fecha y el desfase de la serie declarado.
 * Ejecución: node --experimental-strip-types --test scripts/header-metrics.test.ts
 */
import test from 'node:test';
import assert from 'node:assert/strict';

// @ts-expect-error TS5097: la extensión explícita la exige node --experimental-strip-types.
import { cleanHeaderHistory, reconcileHeaderMetrics } from '../lib/market/header-metrics.ts';

const bar = (date: string, close: number) => ({
    date, open: close - 1, high: close + 2, low: close - 2, close,
});

void test('UBER: premercado 16-dic sin métricas fechadas usa el OHLC de la vela del 14 y declara el desfase', () => {
    const metrics = reconcileHeaderMetrics({
        quote: {
            open: 88, high: 90, low: 87, // sin fechar: no se pintan como de hoy
            previousClose: 89.5, previousCloseDate: '2026-12-15',
            tradingDate: '2026-12-16', priceSession: 'pre', currency: 'USD',
        },
        history: [bar('2026-12-11', 85), bar('2026-12-14', 86)],
        chartCurrency: 'USD',
    });
    assert.equal(metrics.source, 'chart');
    assert.equal(metrics.sessionDate, '2026-12-14');
    assert.deepEqual([metrics.open, metrics.high, metrics.low], [85, 88, 84]);
    // El cierre anterior fechado de la cotización (15-dic) manda sobre el del gráfico.
    assert.equal(metrics.previousClose, 89.5);
    assert.equal(metrics.previousDate, '2026-12-15');
    // Ese cierre es posterior a la vela del OHLC (14-dic): es el cierre
    // regular, no un «cierre anterior» a esa sesión.
    assert.equal(metrics.previousCloseLabel, 'regular');
    assert.deepEqual(metrics.chartLag, { chartDate: '2026-12-14', quoteDate: '2026-12-16' });
});

void test('ASTS: premercado normal con serie hasta ayer no genera línea de desfase', () => {
    const metrics = reconcileHeaderMetrics({
        quote: { tradingDate: '2026-12-16', priceSession: 'pre', currency: 'USD' },
        history: [bar('2026-12-14', 70), bar('2026-12-15', 72)],
        chartCurrency: 'USD',
    });
    assert.equal(metrics.source, 'chart');
    assert.equal(metrics.sessionDate, '2026-12-15');
    assert.equal(metrics.previousClose, 70);
    assert.equal(metrics.previousDate, '2026-12-14');
    assert.equal(metrics.previousCloseLabel, 'series-previous');
    assert.equal(metrics.chartLag, null);
});

void test('MSFT: métricas fechadas de la cotización mandan y llevan su sesión', () => {
    const metrics = reconcileHeaderMetrics({
        quote: {
            open: 500, high: 512, low: 498,
            metricsSession: '2026-12-15', metricsTimestamp: 1765833600,
            previousClose: 495, previousCloseDate: '2026-12-14',
            tradingDate: '2026-12-16', priceSession: 'pre', currency: 'USD',
        },
        history: [bar('2026-12-14', 490)],
        chartCurrency: 'USD',
    });
    assert.equal(metrics.source, 'quote');
    assert.equal(metrics.sessionDate, '2026-12-15');
    assert.deepEqual([metrics.open, metrics.high, metrics.low], [500, 512, 498]);
    // La serie sigue por detrás: se declara aunque el OHLC sea de la cotización.
    assert.deepEqual(metrics.chartLag, { chartDate: '2026-12-14', quoteDate: '2026-12-16' });
});

void test('SAN.MC: postmercado sin la vela de hoy declara desfase; en EUR sin mezclar divisas', () => {
    const metrics = reconcileHeaderMetrics({
        quote: { tradingDate: '2026-12-16', priceSession: 'post', currency: 'EUR' },
        history: [bar('2026-12-15', 9.4)],
        chartCurrency: 'EUR',
    });
    assert.equal(metrics.source, 'chart');
    assert.deepEqual(metrics.chartLag, { chartDate: '2026-12-15', quoteDate: '2026-12-16' });
    // Velas en otra divisa que la cabecera: ni OHLC ni cierre anterior del gráfico.
    const mixed = reconcileHeaderMetrics({
        quote: { tradingDate: '2026-12-16', priceSession: 'post', currency: 'EUR' },
        history: [bar('2026-12-14', 9.1), bar('2026-12-15', 9.4)],
        chartCurrency: 'USD',
    });
    assert.equal(mixed.source, 'none');
    assert.equal(mixed.previousClose, null);
});

void test('CGEO.L: peniques GBp del gráfico casan con GBX; con GBP no se pinta x100', () => {
    const history = [bar('2026-12-15', 4215)];
    const pence = reconcileHeaderMetrics({
        quote: { tradingDate: '2026-12-16', priceSession: 'pre', currency: 'GBX' },
        history, chartCurrency: 'GBp',
    });
    assert.equal(pence.source, 'chart');
    assert.equal(pence.high, 4217);
    const pounds = reconcileHeaderMetrics({
        quote: { tradingDate: '2026-12-16', priceSession: 'pre', currency: 'GBP' },
        history, chartCurrency: 'GBX',
    });
    assert.equal(pounds.source, 'none');
    assert.equal(pounds.open, null);
});

void test('sin cotización (fallback al cierre del gráfico): OHLC de la vela con su fecha', () => {
    const metrics = reconcileHeaderMetrics({
        quote: null,
        history: [bar('2026-12-14', 86), bar('2026-12-15', 89)],
        chartCurrency: 'USD',
    });
    assert.equal(metrics.source, 'chart');
    assert.equal(metrics.sessionDate, '2026-12-15');
    assert.equal(metrics.previousClose, 86);
    assert.equal(metrics.chartLag, null);
});

void test('OHLC incoherente o sin escala probada: N/D honesto, sin inventar', () => {
    const incoherent = reconcileHeaderMetrics({
        quote: { tradingDate: '2026-12-16', priceSession: 'regular', currency: 'USD' },
        history: [{ date: '2026-12-15', open: 10, high: 9, low: 11, close: 10 }],
        chartCurrency: 'USD',
    });
    assert.equal(incoherent.high, null);
    assert.equal(incoherent.low, null);
    const unproven = reconcileHeaderMetrics({
        quote: { tradingDate: '2026-12-16', priceSession: 'regular', currency: 'USD' },
        history: [bar('2026-12-15', 10)],
        chartCurrency: null,
    });
    assert.equal(unproven.source, 'none');
    assert.deepEqual([unproven.open, unproven.high, unproven.low, unproven.previousClose], [null, null, null, null]);
});

void test('última barra solo con cierre: OHLC de la última vela completa, con su sesión', () => {
    // Gráfico de cierres ok pero tira en N/D: la barra de hoy venía sin
    // OHLC y la de ayer sí traía su vela. Se pinta la de ayer fechada,
    // con el cierre anterior coherente con esa vela, no como si fuera hoy.
    const metrics = reconcileHeaderMetrics({
        quote: { tradingDate: '2026-12-17', priceSession: 'regular', currency: 'USD' },
        history: [
            bar('2026-12-14', 86),
            bar('2026-12-15', 89),
            { date: '2026-12-16', open: null, high: null, low: null, close: 91 },
        ],
        chartCurrency: 'USD',
    });
    assert.equal(metrics.source, 'chart');
    assert.equal(metrics.sessionDate, '2026-12-15');
    assert.deepEqual([metrics.open, metrics.high, metrics.low], [88, 91, 87]);
    assert.equal(metrics.previousClose, 86);
    assert.equal(metrics.previousDate, '2026-12-14');
});

void test('historial desordenado o duplicado: misma limpieza que el gráfico', () => {
    const metrics = reconcileHeaderMetrics({
        quote: null,
        history: [
            bar('2026-12-15', 89),
            { date: '2026-12-15', open: null, high: null, low: null, close: 90 },
            bar('2026-12-14', 86),
        ],
        chartCurrency: 'USD',
    });
    // La duplicada del 15 gana (como en cleanBars) y es solo-cierre, así
    // que el OHLC sale de la vela completa del 14, fechada como tal.
    assert.equal(metrics.source, 'chart');
    assert.equal(metrics.sessionDate, '2026-12-14');
    assert.deepEqual([metrics.open, metrics.high, metrics.low], [85, 88, 84]);
});

void test('premercado: el previous_close es el cierre regular de la sesión del OHLC, no «anterior»', () => {
    // Backend en pre: previous_close := último cierre regular completado,
    // la misma cifra que la cabecera pinta como «vs cierre regular». La
    // tira (OHLC de esa sesión) debe rotularlo «Cierre regular».
    const metrics = reconcileHeaderMetrics({
        quote: {
            open: 500, high: 512, low: 498,
            metricsSession: '2026-12-15', metricsTimestamp: 1765833600,
            previousClose: 505, previousCloseDate: '2026-12-15',
            tradingDate: '2026-12-16', priceSession: 'pre', currency: 'USD',
        },
        history: [bar('2026-12-14', 490), bar('2026-12-15', 505)],
        chartCurrency: 'USD',
    });
    assert.equal(metrics.previousClose, 505);
    assert.equal(metrics.previousCloseLabel, 'regular');
    // Sin fecha del cierre, el contrato de premercado basta para el rótulo.
    const undated = reconcileHeaderMetrics({
        quote: {
            previousClose: 505, previousCloseTimestamp: 1765833600,
            tradingDate: '2026-12-16', priceSession: 'pre', currency: 'USD',
        },
        history: [bar('2026-12-15', 505)],
        chartCurrency: 'USD',
    });
    assert.equal(undated.previousCloseLabel, 'regular');
});

void test('sesión regular y postmercado: el cierre de ayer sí es «anterior»', () => {
    for (const priceSession of ['regular', 'post']) {
        const metrics = reconcileHeaderMetrics({
            quote: {
                open: 510, high: 515, low: 508,
                metricsSession: '2026-12-16', metricsTimestamp: 1765916400,
                previousClose: 505, previousCloseDate: '2026-12-15',
                tradingDate: '2026-12-16', priceSession, currency: 'USD',
            },
            history: [bar('2026-12-15', 505)],
            chartCurrency: 'USD',
        });
        assert.equal(metrics.previousClose, 505, priceSession);
        assert.equal(metrics.previousCloseLabel, 'previous', priceSession);
    }
});

void test('serie desordenada, duplicada o con cierre corrupto: misma limpieza que el gráfico', () => {
    const history = [
        bar('2026-12-15', 72),
        bar('2026-12-14', 70),
        // Duplicada: gana la última aparición, como en cleanBars.
        bar('2026-12-15', 73),
        // Cierre corrupto con OHLC: el gráfico la descarta; la tira también.
        { date: '2026-12-16', open: 99, high: 100, low: 98, close: 0 },
        { date: '2026-12-17', open: 99, high: 100, low: 98, close: Number.NaN },
    ];
    assert.deepEqual(cleanHeaderHistory(history).map((b) => [b.date, b.close]),
        [['2026-12-14', 70], ['2026-12-15', 73]]);
    const metrics = reconcileHeaderMetrics({ quote: null, history, chartCurrency: 'USD' });
    assert.equal(metrics.source, 'chart');
    assert.equal(metrics.sessionDate, '2026-12-15');
    assert.deepEqual([metrics.open, metrics.high, metrics.low], [72, 75, 71]);
    assert.equal(metrics.previousClose, 70);
});
