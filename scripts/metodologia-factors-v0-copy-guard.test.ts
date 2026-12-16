import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

// factors-v0: el párrafo de factores observacionales de /metodologia debe
// describir FIELMENTE lo que calcula el embudo (auditoría 16-nov-2026):
// quality = percentil del moat, momentum = percentil del momentum 12-1,
// value = EY/FCFY en no financieras y P/B+ROE en financieras — nunca
// «spread CFROI-WACC» (eso es la categoría value del SCORE, otra cosa).

const pagina = readFileSync('app/(public)/metodologia/page.tsx', 'utf8');
const es = JSON.parse(readFileSync('lib/i18n/messages/es/landing.json', 'utf8'));
const en = JSON.parse(readFileSync('lib/i18n/messages/en/landing.json', 'utf8'));
const esFactors = es.metodologia.funnel.factorsRest as string;
const enFactors = en.metodologia.funnel.factorsRest as string;

test('la página cablea el párrafo de factores observacionales', () => {
    assert.match(pagina, /t\('landing\.metodologia\.funnel\.factorsStrong'\)/);
    assert.match(pagina, /t\('landing\.metodologia\.funnel\.factorsRest'\)/);
});

test('ES: los tres factores se definen con sus métricas reales', () => {
    assert.match(esFactors, /momentum 12-1/);
    assert.match(esFactors, /puntuación de calidad del foso, versión 2/);
    assert.match(esFactors, /earnings yield \/ FCF yield/);
    assert.match(esFactors, /P\/B/);
    assert.match(esFactors, /ROE/);
    // Declarados observacionales: sin efecto en score/pesos/ranking y sin validar
    // (en llano, sin la jerga PIT/OOS en la página pública).
    assert.match(esFactors, /no entran en el score/i);
    assert.match(esFactors, /todavía no están validados para ordenar/);
});

test('ES: el factor de valor NO se describe como spread CFROI-WACC', () => {
    // El spread CFROI-WACC es la categoría value del score; el factor
    // observacional value usa EY/FCFY (no financieras) y P/B+ROE (financieras).
    const frase = esFactors.split('.')[0];
    assert.doesNotMatch(frase, /spread CFROI-WACC/);
});

test('EN: paridad del párrafo de factores', () => {
    assert.ok(en.metodologia.funnel.factorsStrong);
    assert.match(enFactors, /12-1 momentum/);
    assert.match(enFactors, /quality moat score, version 2/);
    assert.match(enFactors, /earnings yield \/ FCF yield/);
    assert.match(enFactors, /do not enter the score/i);
    assert.match(enFactors, /not yet validated for ranking/);
});

test('sin snake_case crudo en el embudo de /metodologia (ES y EN)', () => {
    // Uso real 2026-12-13: la página pintaba factor_quality y
    // «ok / missing / approx». Las etiquetas visibles se humanizan
    // (mismo criterio que lib/labels.ts); los datos no cambian.
    for (const funnel of [es.metodologia.funnel, en.metodologia.funnel]) {
        for (const texto of Object.values(funnel) as string[]) {
            assert.doesNotMatch(texto, /[a-z]+_[a-z]/, texto);
        }
    }
    assert.match(es.metodologia.funnel.introPost, /disponible \/ sin dato \/ aproximada/);
    assert.match(en.metodologia.funnel.introPost, /available \/ missing \/ approximate/);
});
