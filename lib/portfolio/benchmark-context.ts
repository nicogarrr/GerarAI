/**
 * Contexto de perfil y divisa para la comparativa con el índice de
 * referencia (/portfolio/intelligence). Solo presentación: no recalcula
 * ninguna cifra del backend.
 *
 * El backend compara los retornos de la cartera (en la divisa base del
 * usuario) con la serie nativa del índice (SPY, en USD) sin convertir por
 * divisa. Con base EUR, el alpha y el error de seguimiento mezclan
 * rentabilidad y tipo de cambio; pintarlos sin decirlo es la misma
 * afirmación «bate al SPY» en moneda distinta que ProPicks ya evita.
 * Este módulo decide qué se puede afirmar y qué no, sin inventar datos:
 * símbolo o divisa desconocidos dan «unknown», nunca una divisa supuesta.
 */

import { isTradingHorizon, type TradingHorizon } from '../profile/horizon';

/**
 * Divisa de cotización de los ETF de referencia que el repo conoce
 * (SPY en la comparativa de cartera; EFA/EEM/VNQ/TLT/IEF/GLD/DBC en la
 * ingesta de benchmarks del Strategy Lab). Todos cotizan en USD; un
 * símbolo fuera de la tabla no se adivina.
 */
const BENCHMARK_CURRENCIES: Readonly<Record<string, string>> = {
    SPY: 'USD',
    EFA: 'USD',
    EEM: 'USD',
    VNQ: 'USD',
    TLT: 'USD',
    IEF: 'USD',
    GLD: 'USD',
    DBC: 'USD',
};

export type BenchmarkCurrencyRelation = 'same' | 'different' | 'unknown';
/** Encaje del horizonte guardado con una comparativa anualizada de sesiones diarias. */
export type BenchmarkHorizonFit = 'short' | 'long' | 'unknown';

export interface BenchmarkContext {
    symbol: string;
    /** Divisa de cotización del índice; null si el símbolo no consta. */
    benchmarkCurrency: string | null;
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
}): BenchmarkContext {
    const symbol = typeof input.symbol === 'string' ? input.symbol.trim().toUpperCase() : '';
    const benchmarkCurrency = BENCHMARK_CURRENCIES[symbol] ?? null;
    const baseCurrency = normalizeCurrency(input.baseCurrency);
    const currencyRelation: BenchmarkCurrencyRelation =
        benchmarkCurrency === null || baseCurrency === null
            ? 'unknown'
            : benchmarkCurrency === baseCurrency
              ? 'same'
              : 'different';
    const horizon = isTradingHorizon(input.horizon) ? input.horizon : null;
    const horizonFit: BenchmarkHorizonFit =
        horizon === null ? 'unknown' : horizon === 'intradia' || horizon === 'corto' ? 'short' : 'long';
    return { symbol, benchmarkCurrency, baseCurrency, currencyRelation, horizon, horizonFit };
}
