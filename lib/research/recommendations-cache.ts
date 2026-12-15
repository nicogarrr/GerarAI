import type { PrivateViewScope } from '@/lib/auth/private-view-cache';
import type { RankingItem } from '@/lib/research/recommendations';

/**
 * Copia guardada del ranking de /recomendaciones para cuando el motor no
 * responde o la lectura vence su plazo. Mismo patrón que /plan y
 * /knowledge: la copia volátil va por usuario (una cuenta no ve el ranking
 * de otra en este navegador), el dato lleva su fecha (fetchedAt) y una
 * entrada corrupta o con otra forma se descarta entera: sin copia válida
 * no hay vista guardada, solo el error honesto con reintento.
 *
 * Solo se guarda la última lectura BUENA y completa (sin fuentes caídas):
 * un fallo o una lectura parcial nunca pisan el último ranking entero.
 * Ver components/research/RecommendationsCacheWriter.tsx y la página.
 */
export type RecommendationOrigin = 'portfolio' | 'watchlist' | 'both';

export type CachedRecommendations = {
    items: RankingItem[];
    origins: Record<string, RecommendationOrigin>;
    missing: string[];
    fetchedAt: string;
};

const VERDICTS = new Set(['estudiar', 'vigilar', 'no_prioritaria', 'sin_base']);
const ORIGINS = new Set(['portfolio', 'watchlist', 'both']);

const isRecord = (value: unknown): value is Record<string, unknown> =>
    typeof value === 'object' && value !== null && !Array.isArray(value);

const isFiniteNumber = (value: unknown): value is number =>
    typeof value === 'number' && Number.isFinite(value);

const isNullableFiniteNumber = (value: unknown): value is number | null =>
    value === null || isFiniteNumber(value);

const isStringArray = (value: unknown): value is string[] =>
    Array.isArray(value) && value.every((entry) => typeof entry === 'string');

function isRankingItem(value: unknown): value is RankingItem {
    if (!isRecord(value)) return false;
    if (typeof value.ticker !== 'string' || value.ticker.length === 0) return false;
    if (typeof value.verdict !== 'string' || !VERDICTS.has(value.verdict)) return false;
    if (typeof value.verdict_label !== 'string') return false;
    if (!isNullableFiniteNumber(value.score)) return false;
    // Rangos imposibles (score 9999, confianza 2) no tumban la copia:
    // los acota la puerta/fila al pintar. Aquí solo forma segura.
    if (!isFiniteNumber(value.score_max) || !isFiniteNumber(value.confidence)) return false;
    if (!isNullableFiniteNumber(value.upside_pct)) return false;
    if (typeof value.what !== 'string') return false;
    if (!isStringArray(value.missing_data)) return false;
    if (value.score_components !== undefined) {
        if (!isRecord(value.score_components)) return false;
        if (!Object.values(value.score_components).every(isFiniteNumber)) return false;
    }
    if (value.confidence_blocks_present !== undefined && !isStringArray(value.confidence_blocks_present)) return false;
    if (value.confidence_blocks_total !== undefined && !isFiniteNumber(value.confidence_blocks_total)) return false;
    if (value.confidence_cap !== undefined && !isNullableFiniteNumber(value.confidence_cap)) return false;
    if (
        value.confidence_cap_reason !== undefined &&
        value.confidence_cap_reason !== null &&
        value.confidence_cap_reason !== 'stale_fair_value' &&
        value.confidence_cap_reason !== 'not_publishable' &&
        value.confidence_cap_reason !== 'fair_value_not_plausible' &&
        value.confidence_cap_reason !== 'model_discrepancy' &&
        value.confidence_cap_reason !== 'wide_scenario_range' &&
        value.confidence_cap_reason !== 'model_warnings' &&
        value.confidence_cap_reason !== 'estimated_inputs'
    ) return false;
    if (value.fair_value !== null) {
        if (!isRecord(value.fair_value)) return false;
        if (typeof value.fair_value.publishable !== 'boolean') return false;
        if (typeof value.fair_value.stale !== 'boolean') return false;
        // Campos que la fila lee con .slice/typeof: una copia con tipos
        // rotos se descarta entera en vez de tumbar la vista guardada.
        if (value.fair_value.plausible !== undefined && value.fair_value.plausible !== null &&
            typeof value.fair_value.plausible !== 'boolean') return false;
        if (value.fair_value.as_of !== undefined && value.fair_value.as_of !== null &&
            typeof value.fair_value.as_of !== 'string') return false;
        if (value.fair_value.model_discrepancy !== undefined &&
            typeof value.fair_value.model_discrepancy !== 'boolean') return false;
        if (value.fair_value.scenario_range !== undefined && value.fair_value.scenario_range !== null) {
            const range = value.fair_value.scenario_range;
            if (!isRecord(range) || !isFiniteNumber(range.low) || !isFiniteNumber(range.high)) return false;
        }
        if (value.fair_value.thesis_version !== undefined && value.fair_value.thesis_version !== null &&
            (!isFiniteNumber(value.fair_value.thesis_version) || value.fair_value.thesis_version < 0)) return false;
    }
    for (const key of ['price_as_of', 'thesis_as_of'] as const) {
        if (value[key] !== undefined && value[key] !== null && typeof value[key] !== 'string') return false;
    }
    return true;
}

function isCachedRecommendations(value: unknown): value is CachedRecommendations {
    if (!isRecord(value)) return false;
    if (!Array.isArray(value.items) || value.items.length === 0) return false;
    if (!value.items.every(isRankingItem)) return false;
    // Sin duplicados: la misma empresa dos veces inflaba resumen y
    // «consultadas» de la copia; y una ausente no puede estar a la vez
    // en el ranking y en missing.
    const tickers = value.items.map((item) => (item as RankingItem).ticker.trim().toUpperCase());
    if (tickers.some((ticker) => !ticker)) return false;
    if (new Set(tickers).size !== tickers.length) return false;
    if (!isRecord(value.origins)) return false;
    if (!Object.values(value.origins).every((origin) => typeof origin === 'string' && ORIGINS.has(origin))) return false;
    // Cada fila guardada declara su origen; claves de empresas que no
    // están en la copia no cuentan ni se pintan.
    const originKeys = new Set(Object.keys(value.origins).map((ticker) => ticker.trim().toUpperCase()));
    if (tickers.some((ticker) => !originKeys.has(ticker))) return false;
    if (!isStringArray(value.missing)) return false;
    const missing = value.missing.map((ticker) => ticker.trim().toUpperCase());
    if (missing.some((ticker) => !ticker)) return false;
    if (new Set(missing).size !== missing.length) return false;
    if (missing.some((ticker) => tickers.includes(ticker))) return false;
    if (typeof value.fetchedAt !== 'string' || !Number.isFinite(Date.parse(value.fetchedAt))) return false;
    // Una copia «del futuro» no es la última lectura buena: su fecha
    // mentiría sobre la antigüedad del fallback (5 min de reloj).
    if (Date.parse(value.fetchedAt) > Date.now() + 5 * 60 * 1000) return false;
    return true;
}

export function readCachedRecommendations(
    scope: PrivateViewScope | null,
    userId: string,
): CachedRecommendations | null {
    const value = scope?.read('recommendations', userId);
    return isCachedRecommendations(value) ? value : null;
}

export function writeCachedRecommendations(
    scope: PrivateViewScope | null,
    userId: string,
    entry: CachedRecommendations,
): void {
    if (isCachedRecommendations(entry)) scope?.write('recommendations', userId, entry);
}
