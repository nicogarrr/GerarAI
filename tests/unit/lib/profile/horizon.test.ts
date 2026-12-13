import { describe, expect, it } from 'vitest';

import { HORIZON_DEFAULTS, TRADING_HORIZONS, horizonDefaults, isTradingHorizon } from '@/lib/profile/horizon';

describe('horizonte de inversión', () => {
    it('acepta intradía, corto, medio y largo; rechaza el resto', () => {
        for (const horizon of TRADING_HORIZONS) expect(isTradingHorizon(horizon)).toBe(true);
        expect(isTradingHorizon('scalping')).toBe(false);
        expect(isTradingHorizon(null)).toBe(false);
        expect(isTradingHorizon(42)).toBe(false);
    });

    it('cada perfil tiene rango y módulos propios sin excluir ninguno', () => {
        expect(HORIZON_DEFAULTS.intradia.chartRange).toBe('1D');
        expect(HORIZON_DEFAULTS.corto.chartRange).toBe('5D');
        expect(HORIZON_DEFAULTS.medio.chartRange).toBe('1M');
        expect(HORIZON_DEFAULTS.largo.chartRange).toBe('1A');
        expect(HORIZON_DEFAULTS.intradia.primaryModules).toContain('paper-trading');
        expect(HORIZON_DEFAULTS.largo.primaryModules).toContain('dca');
    });

    it('el horizonte gobierna ficha, alertas y paper sin fingir tiempo real', () => {
        expect(HORIZON_DEFAULTS.intradia.chartType).toBe('candles');
        expect(HORIZON_DEFAULTS.largo.chartType).toBe('line');
        expect(HORIZON_DEFAULTS.intradia.alertType).toBe('price_change');
        expect(HORIZON_DEFAULTS.medio.alertType).toBe('price_above');
        // Suelo de 60 s en paper para todos: intradía no multiplica llamadas.
        for (const h of TRADING_HORIZONS) expect(HORIZON_DEFAULTS[h].paperRefreshSeconds).toBeGreaterThanOrEqual(60);
        expect(HORIZON_DEFAULTS.largo.paperRefreshSeconds).toBeGreaterThan(HORIZON_DEFAULTS.intradia.paperRefreshSeconds);
        expect(HORIZON_DEFAULTS.intradia.reviewMinutes).toBe(15);
        expect(HORIZON_DEFAULTS.largo.reviewMinutes).toBeNull();
    });

    it('sin horizonte guardado cae a medio, sin fingir un perfil', () => {
        expect(horizonDefaults(undefined)).toBe(HORIZON_DEFAULTS.medio);
        expect(horizonDefaults('intradia')).toBe(HORIZON_DEFAULTS.intradia);
    });
});
