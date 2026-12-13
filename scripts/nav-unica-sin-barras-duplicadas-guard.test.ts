/**
 * Navegación única (Nico, 2026-12-13): el menú superior duplicaba la barra
 * lateral y se retiró (SectionNav/HubNav); quedaban dos barras superiores
 * de pestañas con los mismos destinos que los hijos del menú lateral
 * (Panorama/Temas/Cuellos bajo Descubrir; Exposiciones/Inteligencia/
 * Estrés/What-If bajo Cartera) y una fila de enlaces de riesgo en el
 * Resumen de Cartera. Este guard fija que no vuelven. Las pestañas de una
 * misma herramienta (ficha, screener, ProPicks, calendario, Biblioteca
 * fuera del menú) no son navegación duplicada y se quedan.
 * Ejecución: node --experimental-strip-types --test scripts/nav-unica-sin-barras-duplicadas-guard.test.ts
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';

const read = (path: string) => readFileSync(path, 'utf8');

void test('las barras duplicadas ya no existen', () => {
    assert.equal(existsSync('components/market/MarketsHubTabs.tsx'), false);
    assert.equal(existsSync('components/portfolio/PortfolioRiskTabs.tsx'), false);
});

void test('ninguna página las monta y Cartera no repite los enlaces de riesgo', () => {
    for (const path of [
        'app/(root)/mercados/page.tsx',
        'app/(root)/temas/page.tsx',
        'app/(root)/cuellos/page.tsx',
        'app/(root)/risk/page.tsx',
        'app/(root)/portfolio/intelligence/page.tsx',
        'app/(root)/portfolio/stress/page.tsx',
        'app/(root)/portfolio/what-if/page.tsx',
        'components/portfolio/PortfolioTabs.tsx',
    ]) {
        assert.doesNotMatch(read(path), /MarketsHubTabs|PortfolioRiskTabs|riskLinksTitle/, path);
    }
});

void test('los destinos siguen en el menú lateral como hijos de su hub', () => {
    const constants = read('lib/constants.ts');
    for (const href of ['/mercados', '/temas', '/cuellos', '/risk', '/portfolio/intelligence', '/portfolio/stress', '/portfolio/what-if']) {
        assert.match(constants, new RegExp(`href: '${href}'`), href);
    }
});
