import { describe, expect, it } from 'vitest';
import { buildPortfolioInsight, portfolioGainDisplay } from '@/lib/portfolio-insight';

describe('buildPortfolioInsight: coste pendiente de revisión', () => {
    it('una posición con coste por revisar no entra en el % y marca la frase como parcial', () => {
        const insight = buildPortfolioInsight({ holdings: [
            { symbol: 'LIMPIA', cost: 1000, gain: 500, gainPercent: 50 },
            { symbol: 'REVISAR', cost: 3000, gain: -2100, gainPercent: -70, costReviewMessage: 'Divisa del coste sin verificar' },
        ] });
        expect(insight).toMatchObject({ kind: 'movement', direction: 'up', topSymbol: 'LIMPIA', partial: true });
        expect(insight.kind === 'movement' && insight.totalPercent).toBeCloseTo(50, 6);
    });
});

describe('portfolioGainDisplay: una sola regla Inicio/Cartera (A21)', () => {
    it('mixta: mostrable y parcial', () => {
        expect(portfolioGainDisplay({ holdings: [
            { symbol: 'LIMPIA', cost: 1000, gain: 500, gainPercent: 50 },
            { symbol: 'REVISAR', cost: 0, gain: 0, gainPercent: 0, fxMissing: true, costReviewMessage: 'x' },
        ] })).toEqual({ displayable: true, partial: true });
    });
    it('solo revisión: no mostrable', () => {
        expect(portfolioGainDisplay({ holdings: [
            { symbol: 'REVISAR', cost: 0, gain: 0, gainPercent: 0, fxMissing: true, costReviewMessage: 'x' },
        ] })).toEqual({ displayable: false, partial: false });
    });
    it('todas valoradas: mostrable y no parcial', () => {
        expect(portfolioGainDisplay({ holdings: [
            { symbol: 'A', cost: 1000, gain: 500, gainPercent: 50 },
        ] })).toEqual({ displayable: true, partial: false });
    });
});

describe('G/P estimada desde venta ejecutada (last_sell)', () => {
    it('sin cotización pero con venta, entra como en la fila e Inicio; sin venta, no', () => {
        const estimada = { symbol: 'VENDIDA', cost: 1000, gain: 200, gainPercent: 20, quoteMissing: true, pnlBasis: 'last_sell' as const };
        expect(portfolioGainDisplay({ holdings: [estimada] })).toEqual({ displayable: true, partial: false });
        expect(portfolioGainDisplay({ holdings: [{ ...estimada, pnlBasis: null }] })).toEqual({ displayable: false, partial: false });
    });
});
