/**
 * Estrategias ProPicks - Similar a Investing Pro
 *
 * Cada estrategia aplica filtros específicos usando el modelo de scoring avanzado
 */

import type { AdvancedScoreData } from './advancedStockScoring';
import esProPicks from '../i18n/messages/es/propicks.json' with { type: 'json' };

// @ts-expect-error TS5097: la extensión .ts explícita la exige node --experimental-strip-types.
import { missingScoreCategories } from './propicksValidation.ts';

// Uso por literal para el guard de i18n (claves consumidas por objeto).
export const PROPICKS_STRATEGY_KEY_LITERALS = [
    'propicks.strategies.adaptive.name',
    'propicks.strategies.adaptive.description',
    'propicks.strategies.momentum.description',
    'propicks.strategies.defensiva.description',
] as const;

export interface ProPickStrategy {
    id: string;
    name: string;
    description: string;
    categoryWeights: {
        value: number;
        growth: number;
        profitability: number;
        cashFlow: number;
        momentum: number;
        debtLiquidity: number;
    };
    filters: {
        minScore?: number;
        minCategoryScores?: Partial<AdvancedScoreData['categoryScores']>;
        sectors?: string[];
        maxPrice?: number;
        minMarketCap?: number;
    };
}

/**
 * Estrategia única adaptativa - La IA selecciona las mejores acciones según datos reales actuales
 *
 * Pesos calibrados (suman 1.0): valor 20% + crecimiento 20% + rentabilidad 20% +
 * flujo de caja 15% + momentum 15% + deuda/liquidez 10%.
 * Fórmula: strategyScore = round(Σ categoría_i × peso_i / Σ pesos con datos).
 * Criterio único de datos ausentes: la categoría sin datos queda fuera y los
 * pesos se renormalizan (nunca entra como 50 neutro ni como 0).
 * Difiere del score general (que pondera rentabilidad 25% y momentum 10%):
 * la estrategia adaptativa equilibra valor/crecimiento/rentabilidad a partes
 * iguales para rotar entre estilos según el momento de mercado.
 */
export const PROPICKS_STRATEGIES: ProPickStrategy[] = [
    {
        id: 'adaptive',
        name: esProPicks.strategies.adaptive.name,
        description: esProPicks.strategies.adaptive.description,
        categoryWeights: {
            value: 0.20,
            growth: 0.20,
            profitability: 0.20,
            cashFlow: 0.15,
            momentum: 0.15,
            debtLiquidity: 0.10,
        },
        filters: {
            // Sin filtros estrictos - la IA decide basándose en datos reales
            minScore: 60,
        },
    },
    {
        id: 'value',
        name: 'Calidad-valor (rentabilidad sobre coste del capital)',
        description: 'Rentabilidad del capital por encima de su coste: prima esa diferencia (CFROI menos WACC) y la calidad con exigencia de caja y balance. No es valoración por múltiplos: el componente «value» del embudo mide esa diferencia, no lo barata que está la acción',
        categoryWeights: {
            value: 0.35,
            growth: 0.05,
            profitability: 0.25,
            cashFlow: 0.15,
            momentum: 0.05,
            debtLiquidity: 0.15,
        },
        filters: {
            minScore: 60,
        },
    },
    {
        id: 'momentum',
        name: 'Momentum',
        description: esProPicks.strategies.momentum.description,
        categoryWeights: {
            value: 0.10,
            growth: 0.25,
            profitability: 0.15,
            cashFlow: 0.10,
            momentum: 0.40,
            debtLiquidity: 0,
        },
        filters: {
            minScore: 65,
        },
    },
    {
        id: 'defensiva',
        name: 'Defensiva',
        description: esProPicks.strategies.defensiva.description,
        categoryWeights: {
            value: 0.15,
            growth: 0.05,
            profitability: 0.30,
            cashFlow: 0.20,
            momentum: 0.05,
            debtLiquidity: 0.25,
        },
        filters: {
            minScore: 65,
        },
    },
];

/**
 * Obtiene una estrategia por ID
 */
export function getStrategyById(id: string): ProPickStrategy | undefined {
    return PROPICKS_STRATEGIES.find(s => s.id === id);
}

/**
 * Calcula score ponderado según estrategia, renormalizando los pesos sobre
 * las categorías con datos (criterio único: la ausente no vale 50 ni 0; se
 * detecta por scoreCoverage del scoring avanzado o por los flags
 * *_neutral_sin_datos de facts en picks del embudo). Sin ninguna categoría
 * con datos, 0.
 */
export function calculateStrategyScore(
    advancedScore: AdvancedScoreData,
    strategy: ProPickStrategy
): number {
    const { categoryScores } = advancedScore;
    const { categoryWeights } = strategy;
    const missing = new Set(
        advancedScore.scoreCoverage?.missingCategories
        ?? missingScoreCategories(advancedScore.facts ?? {}),
    );
    const keys = Object.keys(categoryWeights) as Array<keyof typeof categoryWeights>;
    const present = keys.filter((key) => !missing.has(key));
    const coveredWeight = present.reduce((sum, key) => sum + categoryWeights[key], 0);
    if (coveredWeight <= 0) return 0;
    return Math.round(
        present.reduce((sum, key) => sum + categoryScores[key] * categoryWeights[key], 0)
        / coveredWeight,
    );
}

/**
 * Verifica si una acción pasa los filtros de una estrategia
 */
export function passesStrategyFilters(
    advancedScore: AdvancedScoreData,
    strategy: ProPickStrategy,
    sector?: string,
    price?: number,
    marketCap?: number
): boolean {
    const { filters } = strategy;

    // Verificar score mínimo
    if (filters.minScore && advancedScore.overallScore < filters.minScore) {
        return false;
    }

    // Verificar scores mínimos por categoría. Sin datos en la categoría el
    // mínimo no es verificable: no pasa (el placeholder 50/0 no es evidencia).
    if (filters.minCategoryScores) {
        const missing = new Set(
            advancedScore.scoreCoverage?.missingCategories
            ?? missingScoreCategories(advancedScore.facts ?? {}),
        );
        for (const [category, minScore] of Object.entries(filters.minCategoryScores)) {
            if (missing.has(category)) return false;
            if (advancedScore.categoryScores[category as keyof typeof advancedScore.categoryScores] < minScore!) {
                return false;
            }
        }
    }

    // Verificar sector
    if (filters.sectors && sector && !filters.sectors.includes(sector)) {
        return false;
    }

    // Verificar precio máximo
    if (filters.maxPrice && price && price > filters.maxPrice) {
        return false;
    }

    // Verificar market cap mínimo
    if (filters.minMarketCap && marketCap && marketCap < filters.minMarketCap) {
        return false;
    }

    return true;
}

/**
 * Candidato mínimo para el rebalanceo (estructural: ProPick lo satisface).
 * Módulo puro (sin imports de runtime): importable en tests sin red.
 */
export interface RankedCandidate {
    symbol: string;
    score: number;
    strategyScore?: number | null;
    asOf?: string;
}

/**
 * Selección con tope de rotación (turnover cap) para el rebalanceo.
 *
 * Regla:
 *  1. Ordena candidatos por `strategyScore` (respaldo `score`), descendente y
 *     estable; deduplica por símbolo quedándose con el mejor rank.
 *  2. Objetivo top-20. Los incumbentes (`previousSymbols`) que sigan dentro
 *     del top-30 se mantienen (orden de rank, máx 20).
 *  3. Las huecos se rellenan con las mejores entradas nuevas, con tope de
 *     8 símbolos nuevos por rebalanceo (bootstrap con `previousSymbols`
 *     vacío: sin tope, devuelve el top-20).
 *  4. Re-estampa `asOf` (fecha del rebalanceo) en los seleccionados.
 */
export function selectRebalancedPicks<T extends RankedCandidate>(
    candidates: readonly T[],
    previousSymbols: readonly string[],
    asOf: string
): T[] {
    const previous = new Set(previousSymbols);
    const seen = new Set<string>();
    const ranked = [...candidates]
        .sort((a, b) => (b.strategyScore ?? b.score) - (a.strategyScore ?? a.score))
        .filter((c) => {
            if (seen.has(c.symbol)) return false;
            seen.add(c.symbol);
            return true;
        });
    // Incumbentes dentro del top-30 se mantienen (orden de rank, máx 20).
    const kept = ranked.slice(0, 30).filter((c) => previous.has(c.symbol)).slice(0, 20);
    const keptSymbols = new Set(kept.map((c) => c.symbol));
    // Entradas nuevas con tope de rotación.
    const freeSlots = 20 - kept.length;
    const newCap = previousSymbols.length === 0 ? freeSlots : Math.min(8, freeSlots);
    const added = ranked
        .filter((c) => !previous.has(c.symbol) && !keptSymbols.has(c.symbol))
        .slice(0, Math.max(0, newCap));
    const chosen = new Set([...kept, ...added].map((c) => c.symbol));
    return ranked.filter((c) => chosen.has(c.symbol)).map((c) => ({ ...c, asOf }));
}
