import { describe, expect, it } from 'vitest';
import { benchmarkComparison, benchmarkContext } from '@/lib/portfolio/benchmark-context';

describe('benchmarkContext: divisa', () => {
    it('base EUR frente a SPY (USD): comparativa con divisa mezclada', () => {
        const ctx = benchmarkContext({ symbol: 'SPY', baseCurrency: 'EUR', horizon: 'largo' });
        expect(ctx.benchmarkCurrency).toBe('USD');
        expect(ctx.baseCurrency).toBe('EUR');
        expect(ctx.currencyRelation).toBe('different');
    });
    it('base USD frente a SPY: misma divisa, sin mezcla', () => {
        expect(benchmarkContext({ symbol: 'SPY', baseCurrency: 'USD', horizon: null }).currencyRelation).toBe('same');
    });
    it('normaliza minúsculas y espacios en símbolo y divisa', () => {
        const ctx = benchmarkContext({ symbol: ' spy ', baseCurrency: ' eur ', horizon: 'medio' });
        expect(ctx.symbol).toBe('SPY');
        expect(ctx.currencyRelation).toBe('different');
    });
    it('símbolo desconocido: divisa no supuesta', () => {
        const ctx = benchmarkContext({ symbol: 'XXXX', baseCurrency: 'EUR', horizon: 'medio' });
        expect(ctx.benchmarkCurrency).toBeNull();
        expect(ctx.currencyRelation).toBe('unknown');
    });
    it('IBEX 35 en EUR frente a base EUR: misma divisa', () => {
        const ctx = benchmarkContext({ symbol: '^IBEX', baseCurrency: 'EUR', horizon: 'medio' });
        expect(ctx.benchmarkCurrency).toBe('EUR');
        expect(ctx.currencyRelation).toBe('same');
    });
    it('mezcla USD+EUR frente a base EUR: sigue mezclando divisa', () => {
        const ctx = benchmarkContext({
            symbol: 'URTH 60 % + IEAG.AS 40 %',
            baseCurrency: 'EUR',
            horizon: 'largo',
            components: [{ currency: 'USD' }, { currency: 'EUR' }],
        });
        expect(ctx.benchmarkCurrencies).toEqual(['USD', 'EUR']);
        expect(ctx.benchmarkCurrency).toBeNull();
        expect(ctx.currencyRelation).toBe('different');
    });
    it('mezcla solo EUR frente a base EUR: misma divisa', () => {
        const ctx = benchmarkContext({
            symbol: 'MEZCLA EUR',
            baseCurrency: 'EUR',
            horizon: 'largo',
            components: [{ currency: 'EUR' }, { currency: 'EUR' }],
        });
        expect(ctx.currencyRelation).toBe('same');
    });
    it('divisa base ausente o no ISO: unknown, nunca same', () => {
        for (const baseCurrency of [null, undefined, '', 'EURO', 'EU', 42]) {
            expect(benchmarkContext({ symbol: 'SPY', baseCurrency, horizon: null }).currencyRelation).toBe('unknown');
        }
    });
});

describe('benchmarkContext: perfil', () => {
    it('intradía y corto no encajan con la comparativa anualizada', () => {
        expect(benchmarkContext({ symbol: 'SPY', baseCurrency: 'EUR', horizon: 'intradia' }).horizonFit).toBe('short');
        expect(benchmarkContext({ symbol: 'SPY', baseCurrency: 'EUR', horizon: 'corto' }).horizonFit).toBe('short');
    });
    it('medio y largo sí encajan', () => {
        expect(benchmarkContext({ symbol: 'SPY', baseCurrency: 'EUR', horizon: 'medio' }).horizonFit).toBe('long');
        expect(benchmarkContext({ symbol: 'SPY', baseCurrency: 'EUR', horizon: 'largo' }).horizonFit).toBe('long');
    });
    it('sin horizonte guardado o con valor inválido: unknown y horizon null', () => {
        for (const horizon of [null, undefined, '', 'semanal', 7]) {
            const ctx = benchmarkContext({ symbol: 'SPY', baseCurrency: 'EUR', horizon });
            expect(ctx.horizon).toBeNull();
            expect(ctx.horizonFit).toBe('unknown');
        }
    });
});

describe('benchmarkComparison: moneda de la serie frente a moneda de los pesos', () => {
    const ctx = benchmarkContext({ symbol: 'EZU', baseCurrency: 'EUR', horizon: null });
    const data = { base_currency: 'EUR', currency_converted: true, portfolio_currency: 'EUR' };
    it('mantiene cada etiqueta aunque solo el índice se haya pasado a EUR', () => {
        expect(benchmarkComparison(ctx, { ...data, portfolio_currency: 'USD' })).toEqual({
            portfolioCurrency: 'USD', portfolioInBase: false, benchmarkConverted: true, comparable: false,
        });
    });
    it('referencia y cartera en base: conserva el cálculo nativo o convertido', () => {
        for (const symbol of ['^IBEX', 'EZU']) {
            const context = benchmarkContext({ symbol, baseCurrency: 'EUR', horizon: null });
            expect(benchmarkComparison(context, data).comparable).toBe(true);
        }
    });
    it.each([
        { portfolio_currency: null }, { portfolio_currency: undefined }, { portfolio_currency: 'USD' },
        { base_currency: 'GBP' }, { base_currency: null },
        { currency_converted: false }, { missing_fx_currencies: ['USD'] },
    ])('sin base común demostrada no muestra cifras relativas: %j', (override) => {
        expect(benchmarkComparison(ctx, { ...data, ...override }).comparable).toBe(false);
    });
});
