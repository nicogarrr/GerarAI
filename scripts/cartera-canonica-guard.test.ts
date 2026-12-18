/**
 * Cartera canónica Inicio=Cartera (auditoría 2026-12-15): neto explicado
 * (bruto + caja − deuda, también con efectivo negativo), una sola
 * declaración de fecha caja/posiciones, coste derivado del ledger
 * etiquetado por procedencia y cobertura de valor justo con las
 * orientativas contadas aparte. Rampa progresiva por perfil con
 * resumen llano visible y detalle tras desplegable táctil >=44 px,
 * sin scroll horizontal en lo tocado.
 * Ejecución: node --experimental-strip-types --test scripts/cartera-canonica-guard.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

// @ts-expect-error TS5097: extensión explícita para node strip-types.
import { aggregatedUnitCost, ledgerQuantityDiffers, netWorthBreakdown, portfolioAsOf, portfolioAsOfDeclaration, portfolioAsOfWithQuality, unverifiedCostBasis } from '../lib/portfolio/cartera-canonical.ts';

const read = (path: string) => readFileSync(new URL(`../${path}`, import.meta.url), 'utf8');

describe('neto canónico bruto/caja/deuda', () => {
    it('efectivo negativo sin split es deuda que resta, no caja con signo', () => {
        const b = netWorthBreakdown({ equityValue: 10000, cash: -4200, totalValue: 5800 });
        assert.equal(b.cashAssets, 0);
        assert.equal(b.marginDebt, 4200);
        assert.equal(b.cashNet, -4200);
        assert.equal(b.hasDebt, true);
        assert.equal(b.reconciles, true);
    });

    it('con split del backend se respeta y cuadra al céntimo', () => {
        const b = netWorthBreakdown({
            equityValue: 9281.46, cash: -3669.96, cashAssets: 200.85, marginDebt: 3870.81, totalValue: 5611.5,
        });
        assert.equal(b.cashAssets, 200.85);
        assert.equal(b.marginDebt, 3870.81);
        assert.equal(b.reconciles, true);
    });

    it('caja positiva sin deuda no inventa deuda', () => {
        const b = netWorthBreakdown({ equityValue: 1000, cash: 250, totalValue: 1250 });
        assert.equal(b.hasDebt, false);
        assert.equal(b.cashNet, 250);
    });
});

describe('as-of único caja/posiciones', () => {
    it('misma fecha = foto única; distintas = mezcla declarada', () => {
        assert.deepEqual(
            portfolioAsOf({ cash: 10, cashAsOf: '2026-12-14', positionsAsOf: '2026-12-14' }),
            { kind: 'single', date: '2026-12-14' },
        );
        assert.equal(
            portfolioAsOf({ cash: -4200, cashAsOf: '2026-11-30', positionsAsOf: '2026-12-14' }).kind,
            'mixed',
        );
    });

    it('caja sin fecha o posiciones sin fecha se declara, no se hereda', () => {
        assert.equal(portfolioAsOf({ cash: 10, cashAsOf: null, positionsAsOf: '2026-12-14' }).kind, 'cash-undated');
        assert.equal(portfolioAsOf({ cash: 10, cashAsOf: '2026-12-14', positionsAsOf: null }).kind, 'positions-undated');
        assert.equal(portfolioAsOf({ cash: 10 }).kind, 'undated');
    });

    it('sin caja la fecha es la de posiciones, sin foto de caja fingida', () => {
        assert.deepEqual(
            portfolioAsOf({ cash: 0, cashAsOf: '2026-01-01', positionsAsOf: '2026-12-14' }),
            { kind: 'single', date: '2026-12-14' },
        );
    });
});

describe('coste sin verificar por procedencia', () => {
    it('solo ledger o extracto; cualquier otra fuente es desconocida', () => {
        assert.equal(unverifiedCostBasis('trades_ledger'), 'trades_ledger');
        assert.equal(unverifiedCostBasis('stored_snapshot'), 'stored_snapshot');
        assert.equal(unverifiedCostBasis('ibkr'), null);
        assert.equal(unverifiedCostBasis(undefined), null);
    });

    it('cantidad del ledger distinta de la posición se declara', () => {
        assert.equal(ledgerQuantityDiffers(10, 12), true);
        assert.equal(ledgerQuantityDiffers(10, 10), false);
        assert.equal(ledgerQuantityDiffers(null, 10), false);
    });
});

describe('cableado Inicio = Cartera', () => {
    it('ambas superficies usan el módulo canónico y las mismas claves', () => {
        for (const path of [
            'components/PersonalizedOverview.tsx',
            'components/portfolio/PortfolioAtAGlance.tsx',
            'components/portfolio/PortfolioSummary.tsx',
        ]) {
            const src = read(path);
            assert.match(src, /netWorthBreakdown/, path);
            // Forma vigente en AtAGlance: reconciliationWithDebt (y aviso de
            // descuadre con la diferencia). Mismo contrato, clave nueva.
            assert.match(src, /netWorthWithDebt|reconciliationWithDebt/, path);
            if (path.endsWith('PortfolioAtAGlance.tsx')) {
                // El descuadre se avisa en rojo con la diferencia, nunca en silencio.
                assert.match(src, /portfolio-reconciliation-mismatch/, 'AtAGlance avisa el descuadre con la diferencia');
                assert.match(src, /reconciliationMismatch', \{ diff: format\(reconciliationDiff\) \}\)/, 'el aviso lleva la diferencia formateada');
            }
            assert.match(src, /portfolio-net-worth-breakdown|netWorthWithDebt|reconciliationWithDebt/, path);
        }
        for (const path of ['components/PersonalizedOverview.tsx', 'components/portfolio/PortfolioAtAGlance.tsx']) {
            const src = read(path);
            assert.match(src, /portfolioAsOf/, path);
            assert.match(src, /portfolioAsOfDeclaration/, path);
            assert.match(src, /PortfolioBeginnerRamp/, path);
        }
    });

    it('la procedencia del coste viaja del backend a la fila', () => {
        const actions = read('lib/actions/portfolio.actions.ts');
        assert.match(actions, /costUnverifiedBasis/);
        assert.match(actions, /cost_unverified/);
        const holdings = read('components/portfolio/PortfolioHoldings.tsx');
        assert.match(holdings, /ledgerShort/);
        assert.match(holdings, /ledgerPnlText/);
        assert.match(holdings, /costQuantityMismatch/);
        assert.match(holdings, /fairValueCoverageIndicative/);
    });

    it('rampa progresiva: resumen llano visible, detalle tras desplegable >=44px, sin nowrap', () => {
        const ramp = read('components/portfolio/PortfolioBeginnerRamp.tsx');
        assert.match(ramp, /beginner\.summary/);
        assert.match(ramp, /beginner\.nextStep/);
        assert.match(ramp, /<details/);
        assert.match(ramp, /min-h-\[44px\]/);
        assert.match(ramp, /levelBeginner/);
        assert.match(ramp, /levelIntermediate/);
        assert.match(ramp, /levelExpert/);
        assert.doesNotMatch(ramp, /whitespace-nowrap|overflow-x/);
        const home = read('components/PersonalizedOverview.tsx');
        assert.match(home, /home\.fair\.indicative/);
    });

    it('claves nuevas en es y en', () => {
        for (const lang of ['es', 'en']) {
            const portfolio = JSON.parse(read(`lib/i18n/messages/${lang}/portfolio.json`));
            for (const key of ['ledgerShort', 'snapshotShort', 'ledgerPnlText', 'costQuantityMismatch', 'fairValueCoverageIndicative']) {
                assert.ok(portfolio.holdings[key], `${lang} holdings.${key}`);
            }
            for (const key of ['asOfSingle', 'cashUndatedPositions', 'positionsUndatedCash', 'asOfUndated', 'cashPositionsRangeAsOf', 'positionsRangeAsOf', 'cashRangeAsOf']) {
                assert.ok(portfolio.summary[key], `${lang} summary.${key}`);
            }
            for (const key of ['summary', 'nextStep', 'levelsTitle', 'stepTotal', 'stepGain', 'stepFairValue', 'intermediate', 'expert']) {
                assert.ok(portfolio.beginner[key], `${lang} beginner.${key}`);
            }
            const home = JSON.parse(read(`lib/i18n/messages/${lang}/home.json`));
            assert.ok(home.fair.indicative, `${lang} fair.indicative`);
        }
    });
});

describe('fechas mezcladas dentro de cada lado', () => {
    it('caja y posición más antigua el mismo día pero posiciones de dos días no es foto única', () => {
        const asOf = portfolioAsOfWithQuality(
            { cash: 10, cashAsOf: '2026-12-15', positionsAsOf: '2026-12-15' },
            { cashDate: '2026-12-15', positionsDate: '2026-12-15', cashNewest: '2026-12-15', positionsNewest: '2026-12-17' },
        );
        assert.equal(asOf.kind, 'mixed');
        const declaration = portfolioAsOfDeclaration(asOf);
        assert.equal(declaration.key, 'portfolio.summary.cashPositionsRangeAsOf');
        assert.equal(declaration.dates.positionsNewest, '2026-12-17');
    });

    it('sin caja y posiciones de dos días declara el rango sin fingir caja', () => {
        const asOf = portfolioAsOf({
            cash: 0, positionsAsOf: '2026-12-15', positionsNewestAsOf: '2026-12-17',
        });
        assert.equal(portfolioAsOfDeclaration(asOf).key, 'portfolio.summary.positionsRangeAsOf');
    });

    it('mismo corte en todo sigue siendo foto única', () => {
        const asOf = portfolioAsOfWithQuality(
            { cash: 10, cashAsOf: '2026-12-15', positionsAsOf: '2026-12-15' },
            { cashDate: '2026-12-15', positionsDate: '2026-12-15', cashNewest: '2026-12-15', positionsNewest: '2026-12-15' },
        );
        assert.deepEqual(asOf, { kind: 'single', date: '2026-12-15' });
    });
});

describe('coste medio agregado panel = gráfico', () => {
    const row = (over: Record<string, unknown>) => ({
        quantity: 10, avgPrice: 20, avgPriceUnverified: null,
        costReviewMessage: null, nativeCurrency: 'USD', ...over,
    });

    it('fila verificada + fila en revisión: cifra combinada etiquetada, como el gráfico', () => {
        const cost = aggregatedUnitCost([
            row({ quantity: 10, avgPrice: 20 }),
            row({ quantity: 10, avgPrice: 99, avgPriceUnverified: 30, costReviewMessage: 'en revisión' }),
        ]);
        assert.equal(cost.avgPrice, null);
        assert.equal(cost.avgPriceUnverified, 25);
    });

    it('fila cerrada sin coste no convierte el panel en N/D si el gráfico pinta línea', () => {
        const cost = aggregatedUnitCost([
            row({ quantity: 10, avgPrice: 20 }),
            row({ quantity: 0, avgPrice: null }),
        ]);
        assert.equal(cost.avgPrice, 20);
    });

    it('largo + corto o coste efectivo ausente: sin cifra en ninguna superficie', () => {
        assert.equal(aggregatedUnitCost([row({ quantity: 10 }), row({ quantity: -5 })]).avgPrice, null);
        assert.equal(aggregatedUnitCost([
            row({ quantity: 10 }),
            row({ quantity: 5, avgPrice: null, avgPriceUnverified: null, costReviewMessage: 'en revisión' }),
        ]).avgPriceUnverified, null);
        assert.equal(aggregatedUnitCost([
            row({ quantity: 10, nativeCurrency: 'USD' }),
            row({ quantity: 10, nativeCurrency: 'EUR' }),
        ]).avgPrice, null);
    });
});
