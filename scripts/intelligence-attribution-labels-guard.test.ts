import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

// @ts-expect-error TS5097
import { etiquetaComponenteAtribucion } from '../lib/labels.ts';

const page = readFileSync('app/(root)/portfolio/intelligence/page.tsx', 'utf8');

test('F282: el catálogo cerrado de componentes tiene etiqueta ES', () => {
    const esperadas: Record<string, string> = {
        fundamental_growth: 'Crecimiento fundamental',
        multiple: 'Múltiplo',
        dividends: 'Dividendos',
        buybacks: 'Recompras',
        dilution: 'Dilución',
        fx: 'Divisa',
        sizing: 'Contribución ponderada',
    };
    for (const [key, label] of Object.entries(esperadas)) {
        assert.equal(etiquetaComponenteAtribucion(key), label, key);
    }
});

test('F282: clave desconocida -> se humaniza, nunca snake_case ni oculta', () => {
    assert.equal(etiquetaComponenteAtribucion('nuevo_componente'), 'nuevo componente');
});

test('F282: la cabecera de la tabla ya no pinta la clave cruda', () => {
    assert.match(page, /\{etiquetaComponenteAtribucion\(key(?:, f\.locale)?\)\}/);
    assert.doesNotMatch(page, /key\.replaceAll\('_', ' '\)/);
});

test('F333: las tres tablas anchas y ambas matrices ofrecen scroll local; las demás conservan el reflujo', () => {
    const scroll = 'scroll-affordance-x mt-4 overflow-x-auto [contain:layout_paint]';
    for (const label of ['contributionAria', 'attributionAria', 'rmContributionTitle']) {
        assert.ok(page.includes(`aria-label={ti('portfolio.intelligence.${label}')} className="${scroll}" role="region" tabIndex={0}`), label);
    }
    const matrix = page.slice(page.indexOf('function CorrelationMatrix('), page.indexOf('</table>', page.indexOf('function CorrelationMatrix(')));
    assert.ok(matrix.includes(`className="${scroll}`));
    assert.match(matrix, /role="region" tabIndex=\{0\}/);
    assert.equal((page.match(/<CorrelationMatrix\b/g) ?? []).length, 2);
    for (const label of ['accountingTitle', 'rmFactorTitle', 'rmScenarioCol']) {
        assert.ok(page.includes(`aria-label={ti('portfolio.intelligence.${label}')} className="mt-4 overflow-x-visible [contain:layout_paint]"`), label);
    }
    assert.doesNotMatch(page, /<table[^>]+min-w-\[\d+px\]/);
});

test('sizing names the actual weighted-return calculation, never the position weight',()=>{
    const backend=readFileSync('data-engine/app/services/portfolio_intelligence_service.py','utf8');
    assert.match(backend, /"sizing":\s*\(\s*total_return \* weights.get\(company.id, 0\)/);
    assert.notEqual(etiquetaComponenteAtribucion('sizing'), 'Tamaño de posición');
});
