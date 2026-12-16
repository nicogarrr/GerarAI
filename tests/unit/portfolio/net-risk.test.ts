import { describe, expect, it } from 'vitest';
import { netRisk, weightOnNet } from '@/lib/portfolio/net-risk';

// Auditoría 2026-12-15: bruto ~173 % del neto, mayor posición 61,2 %
// del bruto pero ~106 % del patrimonio neto, sin escenarios.
describe('netRisk: riesgo sobre el patrimonio neto', () => {
    const apalancada = netRisk({
        equityValue: 1730,
        grossExposureValue: 1730,
        cash: -730,
        marginDebt: 730,
        totalValue: 1000,
    });

    it('exposición bruta y deuda sobre el neto', () => {
        expect(apalancada?.leveraged).toBe(true);
        expect(apalancada?.grossExposurePctNet).toBeCloseTo(1.73);
        expect(apalancada?.debtPctNet).toBeCloseTo(0.73);
    });

    it('escenarios −20 %/−40 %: el neto cae más que las posiciones', () => {
        const [menos20, menos40] = apalancada?.scenarios ?? [];
        expect(menos20.netAfter).toBeCloseTo(654);
        expect(menos20.netChangePct).toBeCloseTo(-0.346);
        expect(menos40.netAfter).toBeCloseTo(308);
        expect(menos40.netChangePct).toBeCloseTo(-0.692);
    });

    it('caída que anula el neto (distancia a cero, no a margin call)', () => {
        expect(apalancada?.wipeoutShockPct).toBeCloseTo(-1000 / 1730);
    });

    it('peso de la mayor posición sobre el neto, no solo sobre el bruto', () => {
        expect(weightOnNet(1060, 1000)).toBeCloseTo(1.06);
        expect(weightOnNet(1060, 0)).toBeNull();
        expect(weightOnNet(1060, -50)).toBeNull();
        expect(weightOnNet(null, 1000)).toBeNull();
    });

    it('sin split de deuda, la caja neta negativa es la deuda', () => {
        const risk = netRisk({ equityValue: 1730, grossExposureValue: 1730, cash: -730, totalValue: 1000 });
        expect(risk?.marginDebt).toBe(730);
        expect(risk?.leveraged).toBe(true);
    });

    // Regresión 2026-12-16: largo 150 + corto −50 + deuda 50 (equity
    // firmado 100, neto 50). El bruto del motor es Σ|posición| = 200
    // (400 % del neto, como Riesgo); derivarlo del equity firmado
    // pintaba 200 % en Cartera para la misma cartera.
    it('con cortos el bruto es Σ|posición| del motor, no |equity firmado|', () => {
        const risk = netRisk({
            equityValue: 100,
            grossExposureValue: 200,
            cash: -50,
            marginDebt: 50,
            totalValue: 50,
        });
        expect(risk?.grossExposurePctNet).toBeCloseTo(4);
        expect(risk?.debtPctNet).toBeCloseTo(1);
        expect(risk?.scenarios[0].netAfter).toBeCloseTo(30);
    });

    it('sin bruto del motor no se inventa desde el equity firmado', () => {
        const risk = netRisk({ equityValue: 100, cash: -50, marginDebt: 50, totalValue: 50 });
        expect(risk?.grossExposurePctNet).toBeNull();
        expect(risk?.debtPctNet).toBeCloseTo(1);
    });

    it('sin deuda no hay apalancamiento que declarar', () => {
        const risk = netRisk({ equityValue: 500, grossExposureValue: 500, cash: 500, totalValue: 1000 });
        expect(risk?.leveraged).toBe(false);
        expect(risk?.grossExposurePctNet).toBeCloseTo(0.5);
        expect(risk?.scenarios[0].netChangePct).toBeCloseTo(-0.1);
    });

    it('neto no positivo: ratios null, nunca porcentajes absurdos', () => {
        const risk = netRisk({ equityValue: 100, grossExposureValue: 100, cash: -150, totalValue: -50 });
        expect(risk?.grossExposurePctNet).toBeNull();
        expect(risk?.debtPctNet).toBeNull();
        expect(risk?.wipeoutShockPct).toBeNull();
        expect(risk?.scenarios.every((s) => s.netChangePct === null)).toBe(true);
    });

    it('sin datos no se inventa: null', () => {
        expect(netRisk({ equityValue: null, cash: 0, totalValue: 1000 })).toBeNull();
        expect(netRisk({ equityValue: 100, cash: 0, totalValue: undefined })).toBeNull();
    });
});
