/**
 * Huecos sesión (cifras imposibles y códigos internos en el screener):
 * márgenes/yield extremos se acotan al mostrar (±100 %, como ya hacía el
 * margen de seguridad) y la insignia de ranking no enseña el slug interno.
 * Ejecución: node --experimental-strip-types --test scripts/huecos-cifras-screener-guard.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const results = readFileSync('lib/screener-results.ts', 'utf8');

describe('márgenes extremos acotados al mostrar', () => {
    it('cubre márgenes, yield y margen de seguridad con cota ±100 %', () => {
        assert.ok(results.includes('/^(gross|operating|net|fcf)_margin(_5y)?$/'));
        assert.ok(results.includes("metric === 'dividend_yield_ttm'"));
        assert.ok(results.includes("metric === 'margen_seguridad'"));
        assert.ok(results.includes('Number(value) < -1'));
        assert.ok(results.includes('Number(value) > 1'));
    });

    it('el umbral que escribió la persona no se acota', () => {
        const right = results.slice(results.indexOf('export function formatScreenCriterionRight'));
        assert.ok(!right.includes('bounded'));
    });
});

describe('insignia de ranking sin slug interno', () => {
    it('screenRankingFormulaLabel devuelve solo la etiqueta legible', () => {
        const label = results.slice(results.indexOf('export function screenRankingFormulaLabel'));
        assert.ok(!label.includes('(${trimmed})'));
        assert.ok(label.includes('return metricLabel(trimmed, locale);'));
    });
});
