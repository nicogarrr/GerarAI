/**
 * Contexto de perfil y divisa para la comparativa con el índice de
 * referencia (/portfolio/intelligence). Solo presentación: no recalcula
 * ninguna cifra del backend.
 *
 * La conversión de la referencia y la moneda efectiva de los retornos de
 * cartera son independientes. No se infiere la segunda de la preferencia
 * actual: una estimación con pesos en EUR puede usar cierres en USD.
 */

import type { components } from '../research/openapi.generated';
import { isTradingHorizon, type TradingHorizon } from '../profile/horizon';
import { BENCHMARK_COMPONENTS } from './benchmark-catalog';

/**
 * Divisa de cotización de cada componente del catálogo (MSCI, europeos,
 * renta fija y combinaciones). Un símbolo fuera del catálogo no se
 * adivina: da «unknown», nunca una divisa supuesta.
 */
const BENCHMARK_CURRENCIES: Readonly<Record<string, string>> = Object.fromEntries(
    BENCHMARK_COMPONENTS.map((component) => [component.symbol, component.currency]),
);

export type BenchmarkCurrencyRelation = 'same' | 'different' | 'unknown';
/** Encaje del horizonte guardado con una comparativa anualizada de sesiones diarias. */
export type BenchmarkHorizonFit = 'short' | 'long' | 'unknown';

export interface BenchmarkContext {
    symbol: string;
    /** Divisa única de la referencia; null si no consta o la mezcla lleva varias. */
    benchmarkCurrency: string | null;
    /** Divisas de cotización de los componentes, sin repetir. */
    benchmarkCurrencies: string[];
    /** Divisa base normalizada del usuario; null si no consta o no es ISO. */
    baseCurrency: string | null;
    currencyRelation: BenchmarkCurrencyRelation;
    horizon: TradingHorizon | null;
    horizonFit: BenchmarkHorizonFit;
}

/** Código ISO 4217 en mayúsculas, o null si no consta como tal. */
function normalizeCurrency(value: unknown): string | null {
    if (typeof value !== 'string') return null;
    const code = value.trim().toUpperCase();
    return /^[A-Z]{3}$/.test(code) ? code : null;
}

export function benchmarkContext(input: {
    symbol: unknown;
    baseCurrency: unknown;
    horizon: unknown;
    /** Componentes de la referencia elegida; sin ellos se mira el símbolo. */
    components?: readonly { currency?: unknown }[] | null;
}): BenchmarkContext {
    const symbol = typeof input.symbol === 'string' ? input.symbol.trim().toUpperCase() : '';
    const componentCurrencies = (input.components ?? [])
        .map((component) => normalizeCurrency(component?.currency))
        .filter((currency): currency is string => currency !== null);
    const benchmarkCurrencies = [...new Set(
        componentCurrencies.length > 0
            ? componentCurrencies
            : BENCHMARK_CURRENCIES[symbol]
              ? [BENCHMARK_CURRENCIES[symbol]]
              : [],
    )];
    const benchmarkCurrency = benchmarkCurrencies.length === 1 ? benchmarkCurrencies[0] : null;
    const baseCurrency = normalizeCurrency(input.baseCurrency);
    // «same» solo si TODOS los componentes cotizan en la divisa base: una
    // mezcla MSCI World (USD) + renta fija euro (EUR) frente a base EUR
    // sigue mezclando divisa en su pata de renta variable.
    const currencyRelation: BenchmarkCurrencyRelation =
        benchmarkCurrencies.length === 0 || baseCurrency === null
            ? 'unknown'
            : benchmarkCurrencies.every((currency) => currency === baseCurrency)
              ? 'same'
              : 'different';
    const horizon = isTradingHorizon(input.horizon) ? input.horizon : null;
    const horizonFit: BenchmarkHorizonFit =
        horizon === null ? 'unknown' : horizon === 'intradia' || horizon === 'corto' ? 'short' : 'long';
    return { symbol, benchmarkCurrency, benchmarkCurrencies, baseCurrency, currencyRelation, horizon, horizonFit };
}

/** Los payloads anteriores sin moneda de cartera no prueban una base común. */
export function benchmarkComparison(
    ctx: BenchmarkContext,
    data: Pick<components['schemas']['PortfolioBenchmarkOut'],
        'portfolio_currency' | 'base_currency' | 'currency_converted' | 'missing_fx_currencies'>,
) {
    const portfolioCurrency = normalizeCurrency(data.portfolio_currency);
    const portfolioInBase = ctx.baseCurrency !== null && portfolioCurrency === ctx.baseCurrency;
    const baseMatches = ctx.baseCurrency !== null && normalizeCurrency(data.base_currency) === ctx.baseCurrency;
    const benchmarkConverted = baseMatches && data.currency_converted === true && !data.missing_fx_currencies?.length;
    const comparable = portfolioInBase && benchmarkConverted;
    return { portfolioCurrency, portfolioInBase, benchmarkConverted, comparable };
}
