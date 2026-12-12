/**
 * Guard de cortes silenciosos: toda lista truncada declara cuántos elementos
 * muestra de cuántos hay ("Se muestran N de M"), y «Lo que debe cumplirse»
 * se muestra completo. Una lista cortada sin aviso aparenta ser el total.
 * Ejecución: node --experimental-strip-types --test scripts/silent-cuts-guard.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const tickerPage = readFileSync('app/(root)/research/[ticker]/page.tsx', 'utf8');
const sourcesPage = readFileSync('app/(root)/research/sources/page.tsx', 'utf8');
const panels = readFileSync('components/research/FundamentalModelPanels.tsx', 'utf8');
const insidersSection = readFileSync('components/research/InsidersSection.tsx', 'utf8');

describe('cortes de lista declarados', () => {
    it('operaciones insider: lista truncada con N de M declarado (InsidersSection)', () => {
        // #7304 movio el Form 4 de la pagina a InsidersSection (insidersV2):
        // la proteccion se ancla al componente que trunca de verdad.
        assert.match(insidersSection, /slice\(0, MAX_ROWS\)/);
        // shownRows suma verificadas visibles + desplegadas + sin verificar:
        // es lo realmente pintado, no solo la primera pagina.
        assert.match(insidersSection, /const shownRows = rows\.length \+ moreRows\.length \+ unverifiedRows\.length/);
        assert.match(insidersSection, /research\.insidersV2\.showing', \{ shown: shownRows, total: summary\.transactions_total/);
    });
    it('auditorías por empresa: última visible, historial plegado y 100 de N declarado', () => {
        assert.match(tickerPage, /research\.fichaAuditsShown', \{ total: (?:fmt\.)?formatNumber\(audits\.length/);
        assert.equal(JSON.parse(readFileSync('lib/i18n/messages/es/research.json', 'utf8')).fichaAuditsShown, 'Se muestran 100 de {total} auditorías: la última y hasta 99 anteriores.');
        assert.match(tickerPage, /renderAudit\(ordered\[0\], true\)/);
        assert.match(tickerPage, /previous = ordered\.slice\(1, 100\)/);
        assert.match(tickerPage, /<details[\s\S]*previous\.map\(\(audit\) => renderAudit\(audit, false\)\)/);
    });
    it('auditorías en /research/sources: 8 de N declarado', () => {
        assert.match(sourcesPage, /t\('research\.sourcesPage\.auditsShown', \{ total: formatNumber\(audits\.length/);
        assert.equal(JSON.parse(readFileSync('lib/i18n/messages/es/research.json', 'utf8')).sourcesPage.auditsShown, 'Se muestran 8 de {total} auditorías.');
    });
    it('«Lo que debe cumplirse» se muestra completo, sin corte', () => {
        assert.ok(!panels.includes('what_must_be_true.slice('), 'corte silencioso en lo que debe cumplirse');
    });
    it('comparaciones y previsiones: todas accesibles por paginación con total', () => {
        const list = readFileSync('components/research/ExpectationsList.tsx', 'utf8');
        const pager = readFileSync('components/research/Pager.tsx', 'utf8');
        assert.match(list, /paginate\(main, page, PAGE\)/);
        assert.match(list, /total=\{main\.length\}/);
        assert.match(list, /total=\{pending\.length\}/);
        // «Página x de y» va en su propio span (huérfanos 390px): el contrato es paginación con total, no la adyacencia literal.
        assert.match(pager, /t\('researchShared\.pageOf', \{ current: page, total: pages \}\)/);
        assert.equal(JSON.parse(readFileSync('lib/i18n/messages/es/researchShared.json', 'utf8')).pageOf, 'Página {current} de {total}');
        assert.match(pager, /· \{total\} \{label\}/);
    });
});
