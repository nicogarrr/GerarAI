/**
 * Canales y Vídeos de Inversores retirados (Nico, 2026-12-13):
 * /inversores/videos?inversor=ackman salía vacío (solo 3 de 37 inversores
 * tienen canal confirmado: buffett, pabrai, terry-smith) y
 * /inversores/canales era una lista estática sin uso. Este guard fija que
 * no vuelven ni las rutas ni sus enlaces, y que los enlaces viejos
 * redirigen a destinos vivos en vez de dar 404.
 * Ejecución: node --experimental-strip-types --test scripts/inversores-sin-videos-canales-guard.test.ts
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';

const read = (path: string) => readFileSync(path, 'utf8');

void test('las rutas de canales y vídeos ya no existen', () => {
    assert.equal(existsSync('app/(root)/inversores/canales/page.tsx'), false);
    assert.equal(existsSync('app/(root)/inversores/videos/page.tsx'), false);
    assert.equal(existsSync('app/(root)/inversores/_components/InvestorVideos.tsx'), false);
});

void test('los enlaces viejos redirigen a destinos vivos', () => {
    // Las redirecciones viven en el mapa de lib/routing/legacy-redirects.ts
    // (next.config las consume desde allí; formato vigente).
    const legacy = read('lib/routing/legacy-redirects.ts');
    assert.match(legacy, /'\/inversores\/canales': '\/inversores\/aprender'/);
    assert.match(legacy, /'\/inversores\/videos': '\/inversores'/);
});

void test('ningún menú ni tarjeta enlaza a las rutas retiradas', () => {
    for (const path of [
        'app/(root)/inversores/aprender/page.tsx',
        'components/NavItems.tsx',
        'components/layout/Sidebar.tsx',
        'components/knowledge/KnowledgeHubTabs.tsx',
        'lib/constants.ts',
    ]) {
        assert.doesNotMatch(read(path), /\/inversores\/(canales|videos)/, path);
    }
});

void test('la ficha ya no ofrece la vista Vídeos (vista=videos cae a posiciones)', () => {
    assert.doesNotMatch(read('app/(root)/inversores/_components/investor-views.ts'), /'videos'/);
    const page = read('app/(root)/inversores/[slug]/page.tsx');
    assert.doesNotMatch(page, /InvestorVideos|view === "videos"/);
    // El resto de la ficha sigue: cartera, cartas y conceptos.
    assert.match(page, /getInvestorPortfolio\(slug\)/);
    assert.match(page, /view === "cartas" \? <InvestorLetters/);
    assert.match(page, /<InvestorConcepts slug=\{investor\.slug\} \/>/);
});

void test('Aprender sigue enlazando Conceptos', () => {
    // Enlace vigente: JSX directo en la página de Aprender.
    assert.match(read('app/(root)/inversores/aprender/page.tsx'), /href=["{]`?\/inversores\/conceptos/);
});
