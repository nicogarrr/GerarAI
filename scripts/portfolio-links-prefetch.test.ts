import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

// Cada <Link> de estos ficheros apunta a una ruta dinamica (ficha, riesgo, plan,
// menú compartido): con prefetch automatico, /portfolio lanzaba 8-10 renders RSC
// de servidor a la vez que competian con los estaticos (ttfb 1,4-2,2 s en chunks
// de <2 KB, medido el 3-dic-2026). Sin prefetch, el render ocurre al pulsar.
const FILES = [
    'components/portfolio/PortfolioHoldings.tsx',
    'components/portfolio/PortfolioDividends.tsx',
    'components/portfolio/PortfolioForecast.tsx',
    'components/portfolio/PortfolioTransactions.tsx',
    'components/portfolio/PortfolioAllocation.tsx',
    'components/portfolio/PortfolioTabs.tsx',
    'components/portfolio/SavingsProjection.tsx',
    'components/layout/Sidebar.tsx',
    'components/NavItems.tsx',
];

for (const file of FILES) {
    test(`${file}: todos los <Link> van sin prefetch`, () => {
        const source = readFileSync(file, 'utf8');
        const links = source.match(/<Link\b/g)?.length ?? 0;
        // IntentLink precarga solo con intencion (hover/foco/toque), nunca al
        // montar: el menú tampoco debe disparar renders en segundo plano.
        const intentLinks = source.match(/<IntentLink\b/g)?.length ?? 0;
        assert.ok(links + intentLinks > 0, 'el fichero deberia tener enlaces');
        const withoutPrefetch = source.match(/<Link prefetch=\{false\}/g)?.length ?? 0;
        assert.equal(withoutPrefetch, links);
    });
}

test('IntentLink solo prefetchea con intencion del usuario', () => {
    const source = readFileSync('components/layout/IntentLink.tsx', 'utf8');
    assert.ok(source.includes('prefetch={intent ? true : false}'));
});
