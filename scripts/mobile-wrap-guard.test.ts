import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

/**
 * Guard: wraps huérfanos a 390 px (recorrido móvil, 31-oct-2026).
 * «Página x de y» se partía («de / 2»): va con whitespace-nowrap; el wrap,
 * si hace falta, ocurre antes de la frase entera.
 * (La fila de posiciones de PersonalizedOverview va en su propio PR:
 * necesita fix de layout, no solo NBSP.)
 */

test('«Página x de y» nunca se parte en dos líneas', () => {
    const NOWRAP = 'whitespace-nowrap';
    for (const path of [
        'components/watchlist/WatchlistMembership.tsx',
        'components/research/Pager.tsx',
        'components/research/AnalystTargetsView.tsx',
        'components/watchlist/DcaAlertSettingsList.tsx',
        'app/(root)/research/page.tsx',
    ]) {
        const src = readFileSync(path, 'utf8');
        // El indice de research pinta la posicion por t('researchShared.pageOf'): el texto ES verbatim se comprueba en el dict.
        const migrated = path === 'app/(root)/research/page.tsx' || path === 'components/research/Pager.tsx' || path === 'components/research/AnalystTargetsView.tsx';
        if (migrated) assert.equal(JSON.parse(readFileSync('lib/i18n/messages/es/researchShared.json', 'utf8')).pageOf, 'Página {current} de {total}');
        // WatchlistCount now renders the same translated page label as DCA.
        // Keep the Spanish contract and require the key itself beside nowrap.
        const watchlistCount = path === 'components/watchlist/WatchlistMembership.tsx';
        if (watchlistCount) assert.equal(JSON.parse(readFileSync('lib/i18n/messages/es/watchlist.json', 'utf8')).dca.list.page, 'Página {page} de {pages}');
        // Pager (rediseño medido 18-nov a 320px): el texto ocupa su PROPIA
        // línea en móvil (order-first w-full) en vez de nowrap.
        if (path === 'components/research/Pager.tsx') {
            assert.ok(src.includes('order-first w-full min-w-0 text-center') && src.includes('sm:order-none sm:w-auto'), 'Pager: texto en línea propia en móvil');
            continue;
        }
        const i = src.indexOf(watchlistCount ? 'watchlist.dca.list.page' : migrated ? 'researchShared.pageOf' : 'Página');
        assert.ok(i > 0 && (src.slice(Math.max(0, i - 260), i).includes(NOWRAP) || src.slice(i, i + 400).includes(NOWRAP)), `${path}: «Página» sin nowrap`);
    }
});
