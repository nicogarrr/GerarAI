import { describe, expect, it } from 'vitest';
import { watchlistSummaryQuotes } from '@/lib/watchlist/summary-quotes';
import type { ValuationMonitorLike } from '@/lib/watchlist/list-overview';

const rated: ValuationMonitorLike = {
    fair_value: 120,
    fair_value_publishable: true,
    fair_value_source: 'motor',
    fair_value_label: 'INFERIDO',
    valuation_side: 'infravalorada',
    currency: 'USD',
};

describe('watchlistSummaryQuotes (tarjetas = fila, sin segunda lectura)', () => {
    it('sin entrada en el monitor: override N/D explícito, nunca undefined', () => {
        const [quote] = watchlistSummaryQuotes(
            [{ symbol: 'ASTS', price: 71.33, currency: 'USD' }],
            { items: {} },
        );
        // fairValue definido con value null: la tarjeta no puede caer a
        // /api/valuation-summaries y enseñar una cifra que la fila da N/D.
        expect(quote.fairValue).toBeDefined();
        expect(quote.fairValue.value).toBeNull();
        expect(quote.fairValue.publishable).toBe(false);
    });

    it('monitor caído: mismo motivo de no disponible que la celda de la fila', () => {
        const [quote] = watchlistSummaryQuotes(
            [{ symbol: 'ASTS', price: null, currency: null }],
            { items: {}, unavailable: true },
            'Valoración no disponible ahora mismo.',
        );
        expect(quote.fairValue.value).toBeNull();
        expect(quote.fairValue.reason).toBe('Valoración no disponible ahora mismo.');
    });

    it('entrada fallida (monitorSkipped): N/D aunque el monitor tenga cifra', () => {
        const [quote] = watchlistSummaryQuotes(
            [{ symbol: 'ASTS', price: null, currency: null, monitorSkipped: true }],
            { items: { ASTS: rated } },
        );
        expect(quote.fairValue.value).toBeNull();
    });

    it('con monitor: misma cifra, procedencia y precio que la fila', () => {
        const [quote] = watchlistSummaryQuotes(
            [{ symbol: ' asts ', price: 100, currency: 'USD' }],
            { items: { ASTS: rated } },
        );
        expect(quote.price).toBe(100);
        expect(quote.fairValue).toMatchObject({
            value: 120,
            publishable: true,
            currency: 'USD',
            label: 'INFERIDO',
            source: 'motor',
        });
    });

    it('extremo publicable sin precio en fila: el ratio viaja a la tarjeta para caparlo', () => {
        const [quote] = watchlistSummaryQuotes(
            [{ symbol: 'DEMO', price: null, currency: null }],
            { items: { DEMO: { ...rated, fair_value: 2700, fair_value_ratio: 27 } } },
        );
        expect(quote.fairValue.value).toBe(2700);
        expect(quote.fairValue.ratio).toBe(27);
    });

    it('extremo NO publicable sin precio: cuarentena en la tarjeta, sin cifra', () => {
        const [quote] = watchlistSummaryQuotes(
            [{ symbol: 'DEMO', price: null, currency: null }],
            { items: { DEMO: { ...rated, fair_value: 2700, fair_value_publishable: false, fair_value_source: 'motor_orientativo', fair_value_ratio: 27 } } },
        );
        expect(quote.fairValue.value).toBeNull();
        expect(quote.fairValue.publishable).toBe(false);
        expect(quote.fairValue.reason).toMatch(/cuarentena/);
    });

    it('monitor sin valor justo: N/D con el motivo del backend', () => {
        const [quote] = watchlistSummaryQuotes(
            [{ symbol: 'BN', price: 40, currency: 'USD' }],
            {
                items: {
                    BN: {
                        fair_value: null,
                        fair_value_publishable: false,
                        fair_value_source: null,
                        fair_value_label: '',
                        valuation_side: null,
                        fair_value_reason: 'faltan net_debt.',
                    },
                },
            },
        );
        expect(quote.fairValue.value).toBeNull();
        expect(quote.fairValue.reason).toBe('faltan net_debt.');
    });
});
