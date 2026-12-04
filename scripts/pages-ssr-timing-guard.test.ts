import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

// Instrumentacion de /watchlist y /research (atribucion del TTFB): cada pagina
// crea su timer, mide los awaits que bloquean y registra una sola linea.
for (const [file, route, names] of [
    ['app/(root)/watchlist/page.tsx', '/watchlist', ['auth', 'i18n', 'format', 'state', 'fx', 'coverage', 'basics', 'dated-monitor-basics', 'entries']],
    ['app/(root)/research/page.tsx', '/research-contenido', ['i18n', 'format', 'locale', 'dashboard', 'user-context', 'snapshots-classify', 'snapshots-visible']],
] as const) {
    test(`${file}: timer, tramos y una sola linea de log`, () => {
        const source = readFileSync(file, 'utf8');
        assert.equal(source.match(/createSsrTimer\(\)/g)?.length, 1);
        // /research tiene una segunda linea (/research-conteo): la clasificacion diferida termina tras el primer byte.
        assert.equal(source.match(/ssr\.line\(/g)?.length, file.includes('research') ? 2 : 1);
        if (file.includes('research')) assert.ok(source.includes("ssr.line('/research-conteo', null)"));
        assert.ok(source.includes(`ssr.line('${route}', null)`));
        for (const name of names) assert.ok(source.includes(`ssr.measure('${name}'`), name);
    });
}
