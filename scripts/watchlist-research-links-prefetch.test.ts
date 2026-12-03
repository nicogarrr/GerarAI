import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

// /watchlist lanzaba 18 prefetches RSC al cargar (9 cabeceras de orden y la
// paginacion apuntan a /watchlist?sort=...: cada una renderiza la pagina
// entera con sus lecturas de backend y cotizacion, ttfb 1,3-2,0 s; DCL 21 s,
// load 24 s medidos el 3-dic-2026 con la VM en reposo). /research lanzaba 7
// (ttfb de hasta 5,7 s). Sin prefetch el render ocurre al pulsar.
const FILES = [
    'app/(root)/watchlist/page.tsx',
    'components/watchlist/New13fSection.tsx',
    'components/watchlist/DcaSignalsPanel.tsx',
    'components/watchlist/DcaEvaluateButton.tsx',
    'app/(root)/research/page.tsx',
];

for (const file of FILES) {
    test(`${file}: todos los <Link> van sin prefetch`, () => {
        const source = readFileSync(file, 'utf8');
        const links = source.match(/<Link\b/g)?.length ?? 0;
        assert.ok(links > 0, 'el fichero deberia tener enlaces');
        const withoutPrefetch = source.match(/prefetch=\{false\}/g)?.length ?? 0;
        assert.equal(withoutPrefetch, links);
    });
}
