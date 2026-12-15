import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
// @ts-expect-error Node strip-types needs explicit extension.
import { holdingDisplayMode } from '../lib/portfolio/holding-display.ts';

const source = readFileSync(new URL('../components/PersonalizedOverview.tsx', import.meta.url), 'utf8');

test('Inicio: sin base de coste la posicion muestra valor y peso, no solo N/D', () => {
    assert.match(source, /formatMoney\(h\.value, h\.baseCurrency\)/);
    assert.match(source, /equityValue/);
});

test('Inicio: la rentabilidad solo sale con base de coste y divisa convertida', () => {
    // Una rentabilidad no finita no es una cifra, incluso con un coste válido.
    const h = { cost: 100, value: 110, gainPercent: 10, valueMissing: false, fxMissing: false };
    assert.equal(holdingDisplayMode(h), 'gain');
    for (const patch of [
        { cost: 0 }, { cost: Number.NaN }, { gainPercent: null },
        { gainPercent: Number.NaN }, { gainPercent: Number.POSITIVE_INFINITY },
        { fxMissing: true }, { quoteMissing: true }, { costReviewMessage: 'Sin verificar' },
    ]) assert.equal(holdingDisplayMode({ ...h, ...patch }), 'value');
    assert.equal(holdingDisplayMode({ ...h, quoteMissing: true, pnlBasis: 'last_sell' }), 'gain');
    assert.equal(holdingDisplayMode({ ...h, cost: null, valueMissing: true }), 'na');
    assert.ok(source.includes("holdingDisplayMode(h) === 'gain'"));
    assert.ok(source.includes("home.portfolio.holdingLastTrade"));
    assert.ok(source.includes("home.portfolio.holdingLastSale"));
    assert.ok(source.includes("home.portfolio.estimatedGain"));
});

const breakdown = readFileSync(new URL('../components/portfolio/PortfolioValueBreakdown.tsx', import.meta.url), 'utf8');
test('Inicio: bruto, saldos positivos, deuda y neto tienen etiquetas distintas', () => {
    // i18n: las etiquetas viven en messages/<locale>/portfolio.json.
    const breakdownEs = JSON.parse(readFileSync(new URL('../lib/i18n/messages/es/portfolio.json', import.meta.url), 'utf8'));
    for (const [key, label] of [['positionsGross', 'Posiciones (bruto)'], ['cashPositive', 'Caja (saldos positivos)'], ['marginDebt', 'Deuda de margen'], ['netWorth', 'Patrimonio neto']]) {
        assert.ok(breakdown.includes(`portfolio.breakdown.${key}`), `referencia a ${key}`);
        assert.equal(breakdownEs.breakdown[key], label, label);
    }
    // home.portfolio.weightsNote retirada (diseno 8419: microcopy que no
    // servia); el denominador sigue fijado por buildAllocationSlices abajo.
    assert.ok(!source.includes('home.portfolio.weightsNote'));
    // Peso con el MISMO denominador que Cartera (buildAllocationSlices, A21),
    // no h.value/equityValue: el mismo peso salía distinto en las dos pantallas.
    assert.ok(source.includes('buildAllocationSlices('));
    assert.ok(source.includes('holdingWeights.get(h.symbol)'));
    assert.ok(!source.includes('(h.value / portfolioSummary.equityValue)'));
});
test('Inicio: backend previo no se presenta como deuda bruta y falta FX se declara', () => {
    const breakdownEs = JSON.parse(readFileSync(new URL('../lib/i18n/messages/es/portfolio.json', import.meta.url), 'utf8'));
    assert.ok(breakdown.includes('cashAssets !== undefined && marginDebt !== undefined'));
    assert.ok(breakdown.includes('portfolio.breakdown.cashNet'));
    assert.equal(breakdownEs.breakdown.cashNet, 'Caja / margen neto');
    assert.ok(breakdown.includes("status === 'incomplete_fx'"));
    assert.ok(breakdown.includes('portfolio.breakdown.partialSuffix'));
    assert.equal(breakdownEs.breakdown.partialSuffix, ' (parcial)');
});
