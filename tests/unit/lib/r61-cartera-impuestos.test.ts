/**
 * R61 Cartera núcleo/Impuestos: coherencia de cifras entre pantallas.
 * TWR del tramo visible, factores con métricas imposibles, G/P no finita
 * en Inicio y coste fiscal negativo con cantidad positiva.
 */
import { describe, expect, it } from 'vitest';

import { verifiedPortfolioHistory } from '@/lib/portfolio-history';
import { deriveFactorScores } from '@/lib/portfolio/factor-scores';
import { holdingDisplayMode } from '@/lib/portfolio/holding-display';
import { formatHoldingCell } from '@/lib/taxes/holding-money';
import { naFor } from '@/lib/format';

const row = (date: string, total: number, flow: number, daily: number | null, twr: number | null, extra: Record<string, unknown> = {}) => ({
    snapshot_date: date,
    total_value_base: total,
    net_external_flow_base: flow,
    daily_return: daily,
    cumulative_twr: twr,
    base_currency: 'EUR',
    pricing_coverage: 1,
    metadata: null,
    ...extra,
}) as never;

describe('r61 historial: TWR del tramo visible', () => {
    it('tras un hueco, el TWR no incluye retornos anteriores a start_date', () => {
        const rows = [
            row('2026-01-01', 100, 0, 0, 0),
            row('2026-01-02', 110, 0, 0.1, 0.1),
            // Foto incompleta: corta el tramo, no se puentea.
            row('2026-01-03', 110, 0, 0, 0.1, { pricing_coverage: 0.5 }),
            row('2026-01-04', 121, 0, 0.1, 0.21),
            row('2026-01-05', 133.1, 0, 0.1, 0.331),
        ];
        const history = verifiedPortfolioHistory(rows, 'EUR');
        expect(history?.start_date).toBe('2026-01-04');
        expect(history?.daily_returns).toEqual([0.1, 0.1]);
        // Compuesto de los retornos publicados (21 %), no el acumulado
        // desde el origen (33,1 %) que contaba el tramo anterior al hueco.
        expect(history?.twr).toBeCloseTo(0.21, 12);
    });

    it('serie continua desde la base: TWR igual que antes', () => {
        const rows = [
            row('2026-01-01', 100, 0, 0, 0),
            row('2026-01-02', 101, 0, 0.01, 0.01),
            row('2026-01-03', 113.02, 10, 0.02, 0.0302),
        ];
        expect(verifiedPortfolioHistory(rows, 'EUR')?.twr).toBeCloseTo(0.0302, 12);
    });
});

describe('r61 factores: métrica imposible no satura la banda', () => {
    const base = { sharpe: 1, winRate: 0.6, maxDrawdown: -0.1, observations: 30, snapshots: 30 };
    it('acumulado menor que -100 % es ausencia, no banda 0', () => {
        expect(deriveFactorScores({ ...base, cumulative: -1.5 }).growth).toBeNull();
        expect(deriveFactorScores({ ...base, cumulative: -1 }).growth).toBe(0);
        expect(deriveFactorScores({ ...base, cumulative: 0.1 }).growth).not.toBeNull();
    });
});

describe('r61 Inicio/Cartera: misma regla de G/P mostrable', () => {
    const holding = { cost: 100, value: 110, valueMissing: false, fxMissing: false };
    it('gainPercent NaN/Infinity no se pinta como rentabilidad', () => {
        expect(holdingDisplayMode({ ...holding, gainPercent: Number.NaN })).toBe('value');
        expect(holdingDisplayMode({ ...holding, gainPercent: Number.POSITIVE_INFINITY })).toBe('value');
        expect(holdingDisplayMode({ ...holding, gainPercent: 10 })).toBe('gain');
        expect(holdingDisplayMode({ ...holding, gainPercent: null })).toBe('value');
    });
});

describe('r61 impuestos: coste negativo con cantidad positiva es N/D', () => {
    it('base de coste y plusvalía latente no se pintan desde un coste inválido', () => {
        const record = { quantity: 5, cost_basis: -100, currency: 'EUR' };
        expect(formatHoldingCell('cost_basis', -100, record)).toBe(naFor('es'));
        expect(formatHoldingCell('unrealized_pnl', 600, record)).toBe(naFor('es'));
        // El valor de mercado no depende de la base: sigue visible.
        expect(formatHoldingCell('market_value', 500, record)).not.toBe(naFor('es'));
        // Un corto (cantidad negativa) conserva su coste con signo.
        expect(formatHoldingCell('cost_basis', -100, { quantity: -5, cost_basis: -100, currency: 'EUR' }))
            .not.toBe(naFor('es'));
    });
});
