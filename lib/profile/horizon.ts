/**
 * Horizonte de inversión del usuario: intradía, corto, medio o largo plazo.
 * GerarAI vale para cualquier perfil; el horizonte solo fija los valores por
 * defecto (rango de gráfico y cadencia de revisión), nunca excluye módulos.
 * Módulo puro (sin alias `@/`).
 */

export const TRADING_HORIZONS = ['intradia', 'corto', 'medio', 'largo'] as const;
export type TradingHorizon = (typeof TRADING_HORIZONS)[number];

export function isTradingHorizon(value: unknown): value is TradingHorizon {
    return typeof value === 'string' && (TRADING_HORIZONS as readonly string[]).includes(value);
}

export interface HorizonDefaults {
    /** Rango de gráfico por defecto en la ficha (lib/market/chart-ranges). */
    chartRange: '1D' | '5D' | '1M' | '1A';
    /** Cadencia de revisión sugerida, en minutos; null = sin cadencia intradía. */
    reviewMinutes: number | null;
    /** Módulos que este perfil usa primero (orden de relevancia, no exclusión). */
    primaryModules: readonly string[];
    /** Tipo de gráfico por defecto en la ficha. */
    chartType: 'line' | 'candles';
    /** Tipo de alerta preseleccionado al crear una (el usuario puede cambiarlo). */
    alertType: 'price_above' | 'price_change';
    /** Cadencia de auto-refresco de la valoración paper, en segundos.
     *  Suelo de 60 s: la cuota del proveedor no está verificada y el
     *  intradía no debe multiplicar llamadas; el largo plazo espacia. */
    paperRefreshSeconds: number;
}

export const HORIZON_DEFAULTS: Record<TradingHorizon, HorizonDefaults> = {
    intradia: {
        chartRange: '1D',
        reviewMinutes: 15,
        primaryModules: ['mercados', 'alerts', 'paper-trading', 'risk', 'watchlist'],
        chartType: 'candles', alertType: 'price_change', paperRefreshSeconds: 60,
    },
    corto: {
        chartRange: '5D',
        reviewMinutes: 240,
        primaryModules: ['watchlist', 'alerts', 'screener', 'paper-trading', 'risk'],
        chartType: 'candles', alertType: 'price_change', paperRefreshSeconds: 60,
    },
    medio: {
        chartRange: '1M',
        reviewMinutes: null,
        primaryModules: ['research', 'portfolio', 'alerts', 'propicks', 'plan'],
        chartType: 'line', alertType: 'price_above', paperRefreshSeconds: 300,
    },
    largo: {
        chartRange: '1A',
        reviewMinutes: null,
        primaryModules: ['research', 'portfolio', 'dca', 'plan', 'taxes'],
        chartType: 'line', alertType: 'price_above', paperRefreshSeconds: 900,
    },
};

export function horizonDefaults(value: unknown): HorizonDefaults {
    return HORIZON_DEFAULTS[isTradingHorizon(value) ? value : 'medio'];
}
