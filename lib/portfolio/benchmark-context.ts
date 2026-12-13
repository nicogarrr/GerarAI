/**
 * Contexto de perfil y divisa para la comparativa con el índice de
 * referencia (/portfolio/intelligence). Solo presentación: no recalcula
 * ninguna cifra del backend.
 *
 * El backend compara los retornos de la cartera (en la divisa base del
 * usuario) con la serie nativa de la referencia elegida (S&P 500, MSCI,
 * europeos, renta fija o una combinación) sin convertir por divisa. Con
 * base EUR frente a una referencia en USD, el alpha y el error de
 * seguimiento mezclan
 * rentabilidad y tipo de cambio; pintarlos sin decirlo es la misma
 * afirmación «bate al SPY» en moneda distinta que ProPicks ya evita.
 * Este módulo decide qué se puede afirmar y qué no, sin inventar datos:
 * símbolo o divisa desconocidos dan «unknown», nunca una divisa supuesta.
 */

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
