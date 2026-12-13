/**
 * Catálogo de índices de referencia personalizables (/portfolio/intelligence).
 *
 * Espejo de `data-engine/app/services/benchmark_catalog.py`: mismos
 * símbolos, presets y pesos. El backend valida de nuevo y es la autoridad;
 * este módulo solo decide qué se puede pedir y pinta el selector sin
 * inventar referencias. Reglas compartidas: solo símbolos del catálogo,
 * pesos > 0 que suman 100 (sin renormalizar en silencio), máximo 5
 * componentes a medida y especificación de hasta 64 caracteres (el tope
 * del campo guardado en el perfil).
 */

export interface BenchmarkComponent {
    symbol: string;
    label: string;
    currency: string;
    assetClass: 'equity' | 'bonds' | 'gold' | 'commodities' | 'reit' | 'cash';
    region: string;
    /** false solo en índices de precios (EuroStoxx 50, IBEX 35): sin dividendos. */
    totalReturn: boolean;
}

export const BENCHMARK_COMPONENTS: readonly BenchmarkComponent[] = [
    { symbol: 'SPY', label: 'S&P 500 (SPY)', currency: 'USD', assetClass: 'equity', region: 'us', totalReturn: true },
    { symbol: 'QQQ', label: 'Nasdaq 100 (QQQ)', currency: 'USD', assetClass: 'equity', region: 'us', totalReturn: true },
    { symbol: 'URTH', label: 'MSCI World (URTH)', currency: 'USD', assetClass: 'equity', region: 'world', totalReturn: true },
    { symbol: 'ACWI', label: 'MSCI ACWI (ACWI)', currency: 'USD', assetClass: 'equity', region: 'world', totalReturn: true },
    { symbol: 'EEM', label: 'MSCI Emerging Markets (EEM)', currency: 'USD', assetClass: 'equity', region: 'emerging', totalReturn: true },
    { symbol: 'IEUR', label: 'MSCI Europe (IEUR)', currency: 'USD', assetClass: 'equity', region: 'europe', totalReturn: true },
    { symbol: 'EZU', label: 'MSCI Eurozone (EZU)', currency: 'USD', assetClass: 'equity', region: 'eurozone', totalReturn: true },
    { symbol: 'VGK', label: 'FTSE Europe (VGK)', currency: 'USD', assetClass: 'equity', region: 'europe', totalReturn: true },
    { symbol: 'EFA', label: 'MSCI EAFE (EFA)', currency: 'USD', assetClass: 'equity', region: 'world', totalReturn: true },
    { symbol: '^STOXX50E', label: 'EuroStoxx 50', currency: 'EUR', assetClass: 'equity', region: 'eurozone', totalReturn: false },
    { symbol: '^IBEX', label: 'IBEX 35', currency: 'EUR', assetClass: 'equity', region: 'spain', totalReturn: false },
    { symbol: 'IEAG.AS', label: 'Renta fija agregada euro (IEAG)', currency: 'EUR', assetClass: 'bonds', region: 'eurozone', totalReturn: true },
    { symbol: 'AGGH.AS', label: 'Renta fija global cubierta a EUR (AGGH)', currency: 'EUR', assetClass: 'bonds', region: 'global', totalReturn: true },
    { symbol: 'AGG', label: 'Renta fija agregada EE. UU. (AGG)', currency: 'USD', assetClass: 'bonds', region: 'us', totalReturn: true },
    { symbol: 'TLT', label: 'Tesoro EE. UU. 20+ años (TLT)', currency: 'USD', assetClass: 'bonds', region: 'us', totalReturn: true },
    { symbol: 'IEF', label: 'Tesoro EE. UU. 7-10 años (IEF)', currency: 'USD', assetClass: 'bonds', region: 'us', totalReturn: true },
    { symbol: 'LQD', label: 'Corporativa grado inversión EE. UU. (LQD)', currency: 'USD', assetClass: 'bonds', region: 'us', totalReturn: true },
    { symbol: 'HYG', label: 'Alto rendimiento EE. UU. (HYG)', currency: 'USD', assetClass: 'bonds', region: 'us', totalReturn: true },
    { symbol: 'TIP', label: 'Bonos ligados a inflación EE. UU. (TIP)', currency: 'USD', assetClass: 'bonds', region: 'us', totalReturn: true },
    { symbol: 'EMB', label: 'Deuda emergente en USD (EMB)', currency: 'USD', assetClass: 'bonds', region: 'emerging', totalReturn: true },
    { symbol: 'BIL', label: 'Letras del Tesoro 1-3 meses (BIL)', currency: 'USD', assetClass: 'cash', region: 'us', totalReturn: true },
    { symbol: 'GLD', label: 'Oro (GLD)', currency: 'USD', assetClass: 'gold', region: 'global', totalReturn: true },
    { symbol: 'DBC', label: 'Materias primas (DBC)', currency: 'USD', assetClass: 'commodities', region: 'global', totalReturn: true },
    { symbol: 'VNQ', label: 'Inmobiliario cotizado EE. UU. (VNQ)', currency: 'USD', assetClass: 'reit', region: 'us', totalReturn: true },
];

const COMPONENT_BY_SYMBOL = new Map(BENCHMARK_COMPONENTS.map((c) => [c.symbol, c]));

export type BenchmarkGroup = 'equity' | 'europe' | 'bonds' | 'blend';

export interface BenchmarkPreset {
    id: string;
    group: BenchmarkGroup;
    weights: readonly (readonly [string, number])[];
}

export const BENCHMARK_PRESETS: readonly BenchmarkPreset[] = [
    { id: 'sp500', group: 'equity', weights: [['SPY', 100]] },
    { id: 'nasdaq100', group: 'equity', weights: [['QQQ', 100]] },
    { id: 'msci_world', group: 'equity', weights: [['URTH', 100]] },
    { id: 'msci_acwi', group: 'equity', weights: [['ACWI', 100]] },
    { id: 'msci_emerging', group: 'equity', weights: [['EEM', 100]] },
    { id: 'msci_europe', group: 'europe', weights: [['IEUR', 100]] },
    { id: 'msci_eurozone', group: 'europe', weights: [['EZU', 100]] },
    { id: 'eurostoxx50', group: 'europe', weights: [['^STOXX50E', 100]] },
    { id: 'ibex35', group: 'europe', weights: [['^IBEX', 100]] },
    { id: 'renta_fija_euro', group: 'bonds', weights: [['IEAG.AS', 100]] },
    { id: 'renta_fija_global_eur', group: 'bonds', weights: [['AGGH.AS', 100]] },
    { id: 'renta_fija_eeuu', group: 'bonds', weights: [['AGG', 100]] },
    { id: 'tesoro_largo', group: 'bonds', weights: [['TLT', 100]] },
    { id: 'corporativa_eeuu', group: 'bonds', weights: [['LQD', 100]] },
    { id: 'alto_rendimiento', group: 'bonds', weights: [['HYG', 100]] },
    { id: 'oro', group: 'bonds', weights: [['GLD', 100]] },
    { id: 'global_60_40', group: 'blend', weights: [['URTH', 60], ['IEAG.AS', 40]] },
    { id: 'global_80_20', group: 'blend', weights: [['URTH', 80], ['IEAG.AS', 20]] },
    { id: 'global_40_60', group: 'blend', weights: [['URTH', 40], ['IEAG.AS', 60]] },
    { id: 'europeo_60_40', group: 'blend', weights: [['IEUR', 60], ['IEAG.AS', 40]] },
    { id: 'conservador_20_80', group: 'blend', weights: [['URTH', 20], ['IEAG.AS', 80]] },
    { id: 'mundo_emergentes', group: 'blend', weights: [['URTH', 90], ['EEM', 10]] },
    { id: 'permanente', group: 'blend', weights: [['SPY', 25], ['TLT', 25], ['GLD', 25], ['BIL', 25]] },
    { id: 'all_weather', group: 'blend', weights: [['SPY', 30], ['TLT', 40], ['IEF', 15], ['GLD', 7.5], ['DBC', 7.5]] },
];

export const DEFAULT_BENCHMARK_ID = 'sp500';
export const MAX_BENCHMARK_SPEC_LENGTH = 64;
export const MAX_BENCHMARK_COMPONENTS = 5;

export interface ParsedBenchmark {
    /** Especificación canónica que se manda al backend y se guarda en el perfil. */
    spec: string;
    id: string;
    kind: 'single' | 'blend' | 'custom';
    weights: readonly (readonly [string, number])[];
    components: readonly BenchmarkComponent[];
}

/**
 * Valida una especificación (preset o `custom:SIMBOLO:PESO,...`).
 * Devuelve null si no vale: quien llama decide el aviso, nunca se
 * sustituye por otra referencia en silencio.
 */
export function parseBenchmarkSpec(raw: unknown): ParsedBenchmark | null {
    if (typeof raw !== 'string') return null;
    const spec = raw.trim();
    if (!spec || spec.length > MAX_BENCHMARK_SPEC_LENGTH) return null;
    const preset = BENCHMARK_PRESETS.find((p) => p.id === spec.toLowerCase());
    if (preset) {
        return {
            spec: preset.id,
            id: preset.id,
            kind: preset.weights.length === 1 ? 'single' : 'blend',
            weights: preset.weights,
            components: preset.weights.map(([symbol]) => COMPONENT_BY_SYMBOL.get(symbol)!),
        };
    }
    if (!spec.toLowerCase().startsWith('custom:')) return null;
    const parts = spec.slice('custom:'.length).split(',').map((p) => p.trim()).filter(Boolean);
    if (parts.length === 0 || parts.length > MAX_BENCHMARK_COMPONENTS) return null;
    const seen = new Set<string>();
    const weights: [string, number][] = [];
    for (const part of parts) {
        const cut = part.lastIndexOf(':');
        if (cut <= 0) return null;
        const symbol = part.slice(0, cut).trim().toUpperCase();
        const weight = Number(part.slice(cut + 1).trim().replace(',', '.'));
        if (!COMPONENT_BY_SYMBOL.has(symbol) || seen.has(symbol)) return null;
        if (!Number.isFinite(weight) || weight <= 0 || weight > 100) return null;
        seen.add(symbol);
        weights.push([symbol, weight]);
    }
    const total = weights.reduce((sum, [, weight]) => sum + weight, 0);
    if (Math.abs(total - 100) > 0.01) return null;
    return {
        spec: `custom:${weights.map(([symbol, weight]) => `${symbol}:${weight}`).join(',')}`,
        id: 'custom',
        kind: 'custom',
        weights,
        components: weights.map(([symbol]) => COMPONENT_BY_SYMBOL.get(symbol)!),
    };
}

/** Construye la especificación a medida desde filas del formulario (vacías fuera). */
export function customBenchmarkSpec(rows: readonly { symbol: unknown; weight: unknown }[]): string | null {
    const filled = rows.filter(
        (row) => typeof row.symbol === 'string' && row.symbol.trim() && String(row.weight ?? '').trim(),
    );
    if (filled.length === 0) return null;
    const parsed = parseBenchmarkSpec(
        `custom:${filled.map((row) => `${String(row.symbol).trim()}:${String(row.weight).trim()}`).join(',')}`,
    );
    return parsed?.spec ?? null;
}
