import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
// @ts-expect-error TS5097
import { formatResearchMetric } from '../lib/research/metric-value.ts';
// @ts-expect-error TS5097
import { formatProvenanceValue } from '../lib/research/provenance-format.ts';
// @ts-expect-error TS5097
import { RESEARCH_BPS_UNITS, RESEARCH_FRACTION_UNITS, RESEARCH_PERCENT_UNITS, hasUnverifiedResearchMoneyUnit, researchMoneyUnit } from '../lib/research/monetary-unit.ts';

const renderers = [formatResearchMetric, formatProvenanceValue];

test('Research display accepts the pinned backend catalogue, independent of ICU', () => {
    const backend = readFileSync(new URL('../data-engine/app/valuation/currency.py', import.meta.url), 'utf8');
    const catalogue = backend.match(/ISO_4217_CODES:.*?frozenset\(\s*\[([\s\S]+?)\]\s*\)/)?.[1];
    assert.ok(catalogue, 'backend currency catalogue missing');
    const expected = new Set(Array.from(catalogue.matchAll(/"([A-Z]{3})"/g), ([, code]) => code));
    const seen = new Set<string>();
    const alphabet = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ';
    for (const a of alphabet) for (const b of alphabet) for (const c of alphabet) {
        const code = a + b + c;
        if (researchMoneyUnit(code)?.kind === 'major') seen.add(code);
    }
    assert.deepEqual(seen, expected);
    assert.equal(researchMoneyUnit('cnh')?.kind, 'major');
    for (const alias of ['GBp', 'GBX', 'GBx', 'GBPENCE', 'ZAc', 'ZAC', 'ILA', 'ILa', 'ILX', 'USC']) {
        assert.equal(researchMoneyUnit(alias)?.kind, 'subunit', alias);
    }
    assert.equal(researchMoneyUnit('GBP')?.kind, 'major');
    assert.equal(researchMoneyUnit('USX')?.kind, 'unverified');
});

test('unknown monetary-shaped units lend no currency, scale or per-share suffix', () => {
    for (const format of renderers) {
        for (const unit of ['XYZ', 'xyz/share', 'XYZ/shares', 'xyz_millions', 'XYZ_billions', 'XYZ_per_share', 'XYZ_per_unit', 'USX']) {
            assert.equal(format(7_250_100.125, unit, 'es'), '7.250.100,125', unit);
            assert.equal(format(7_250_100.125, unit, 'en'), '7,250,100.125', unit);
            assert.equal(format(0, unit, 'es'), '0', unit);
            assert.equal(format(null, unit, 'en'), 'N/A', unit);
        }
    }
});

test('preserves subunit magnitudes without turning a pence fact into GBP', () => {
    for (const format of renderers) {
        for (const alias of ['GBp', 'GBX', 'GBx', 'GBPENCE']) {
            assert.equal(format(118.25, alias, 'es'), '118,25 p', alias);
            assert.equal(format(118.25, `${alias}/share`, 'en'), 'p118.25/share', alias);
        }
        assert.equal(format(118.25, 'GBp_per_share', 'es'), '118,25 p/acción');
        assert.equal(format(250.75, 'USC', 'es'), '250,75 ¢');
        assert.equal(format(250.75, 'USC/share', 'en'), '250.75 ¢/share');
        assert.equal(format(125.5, 'ZAc', 'es'), '125,5 ZAC');
        assert.equal(format(125.5, 'ILA', 'en'), '125.5 ILA');
        assert.equal(format(15, 'bps', 'es'), '15 pb');
        assert.equal(format(15, 'bps', 'en'), '15 bps');
    }
});

test('preserves declared monetary scale, reporting currencies and ordinary units', () => {
    for (const format of renderers) {
        assert.match(format(148.4, 'USD_millions', 'es'), /^148,4 M US\$$/);
        assert.match(format(148.4, 'USD_millions', 'en'), /^148\.4 M USD$/);
        assert.match(format(12.5, 'CNH', 'es'), /CNH/);
        assert.match(format(12.5, 'KWD', 'en'), /KWD/);
        assert.match(format(3.1, 'CNY/share', 'es'), /CN[¥Y].*\/acción$/);
        assert.match(format(100, 'GBP', 'en'), /£/);
        assert.match(format(2, 'shares', 'es'), /acciones$/);
        assert.match(format(0.25, 'decimal', 'en'), /25.*%/);
        assert.match(format(50, 'BGN', 'es'), /BGN/);
    }
    assert.equal(formatProvenanceValue(12, 'satélites', 'es'), '12 satélites');
});


test('declared nonmonetary aliases take precedence over the currency shape', () => {
    const core = readFileSync(new URL('../data-engine/app/core/units.py', import.meta.url), 'utf8');
    for (const [backendName, aliases] of [
        ['FRACTION_UNITS', RESEARCH_FRACTION_UNITS], ['PERCENT_UNITS', RESEARCH_PERCENT_UNITS], ['BPS_UNITS', RESEARCH_BPS_UNITS],
    ] as const) {
        const declaration = core.split(backendName + ' = frozenset(')[1]?.split(')')[0];
        assert.ok(declaration, backendName);
        const expected = Array.from(declaration.matchAll(/"([^"]+)"/g), ([, alias]) => alias);
        assert.ok(expected.length > 0, backendName);
        for (const alias of expected) {
            assert.ok(alias === 'pure' || aliases.has(alias), alias);
            assert.equal(researchMoneyUnit(alias), null, alias);
            assert.equal(hasUnverifiedResearchMoneyUnit(alias.toUpperCase()), false, alias);
        }
    }
    for (const format of renderers) {
        for (const alias of ['pct', ' PCT ', '%', 'percent', 'percentage', 'porcentaje']) {
            assert.match(format(0.9, alias, 'es'), /^0,9\s?%$/, alias);
            assert.equal(format(0.9, alias, 'en'), '0.9%', alias);
        }
        assert.equal(format(90, 'basis_points', 'es'), '90 pb');
        assert.equal(format(90, 'basis_points', 'en'), '90 bps');
    }
    for (const unit of ['XYZ', 'XYZ_millions', 'XYZ/share', 'PCT/share', 'BPS_millions']) {
        assert.equal(hasUnverifiedResearchMoneyUnit(unit), true, unit);
    }
});


test('pure remains unitless outside the dedicated margin overlay', () => {
    for (const format of renderers) {
        for (const locale of ['es', 'en'] as const) {
            assert.equal(format(-2, ' pure ', locale), '-2');
            assert.equal(format(-1, 'PURE', locale), '-1');
        }
    }
});


test('keeps source rate aliases and localized monetary suffixes distinct', () => {
    for (const format of renderers) {
        for (const unit of ['fraccion', 'fracción']) {
            assert.match(format(0.25, unit, 'es'), /^25,0\s?%$/);
            assert.equal(format(0.25, unit, 'en'), '25.0%');
        }
        assert.equal(format(12.5, 'USD_per_unit', 'es'), '12,5 USD por unidad');
        assert.equal(format(12.5, 'USD_per_unit', 'en'), '12.5 USD per unit');
        assert.equal(format(118.25, 'GBp_per_share', 'es'), '118,25 p/acción');
        assert.equal(format(118.25, 'GBp_per_share', 'en'), 'p118.25/share');
    }
    assert.equal(formatProvenanceValue(3.1, 'USD/share', 'es'), '3,10 US$/acción');
    assert.equal(formatProvenanceValue(3.1, 'USD/share', 'en'), '3.1 USD/share');
});


test('symbol and share scales retain the active separators in ES and EN', () => {
    for (const format of renderers) {
        assert.equal(format(2723.8, '$m', 'es'), '2.723,8 M US$');
        assert.equal(format(2723.8, '$m', 'en'), '2,723.8 M USD');
        assert.equal(format(255.9, 'millionsOfShares', 'es'), '255,9 M acciones');
        assert.equal(format(255.9, 'millionsOfShares', 'en'), '255.9 M shares');
    }
});
