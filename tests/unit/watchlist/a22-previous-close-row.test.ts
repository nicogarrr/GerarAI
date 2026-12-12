import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import { emptyWatchlistEntry } from '@/lib/watchlist/entry-fallback';

const src = (p: string) => readFileSync(p, 'utf8');

// A22 UX móvil: la fila de seguimiento enseñaba precio y % pero no la
// variación absoluta ni el cierre anterior (patrón Investing que pidió
// Nicolás), aunque ambos datos ya llegaban: el pc de la cotización se leía
// para hasPriorClose y se tiraba, y applyDated descartaba previousClose de
// /api/market/changes. Sin derivar nada restando (split/dividendo mienten).
describe('watchlist: fila precio / variación / cierre anterior', () => {
    it('la entrada vacía nace con previousClose null (N/D honesto)', () => {
        expect(emptyWatchlistEntry('AAPL', null, null).previousClose).toBeNull();
    });

    it('la cotización viva conserva el pc en la unidad mayor del precio', () => {
        const actions = src('lib/actions/watchlist.actions.ts');
        expect(actions).toContain('previousClose:');
        expect(actions).toContain('quote!.pc / unitDivisor');
        // Sin precio o sin cierre previo comparable no se inventa la cifra.
        expect(actions).toContain('price === null || !hasPriorClose(quote) ? null');
    });

    it('el cierre datado también rellena el cierre anterior', () => {
        const page = src('app/(root)/watchlist/page.tsx');
        expect(page).toContain('previousClose: d.previousClose');
    });

    it('la fila pinta cierre anterior etiquetado y variación absoluta con signo', () => {
        const page = src('app/(root)/watchlist/page.tsx');
        // Misma etiqueta i18n que la ficha (es/en ya existen), sin clave nueva.
        expect(page).toContain("t('research.headerQuote.previousClose')");
        expect(page).toContain('formatChangeCell(stock.change, stock.currency)');
        expect(page).toContain('formatChangePercent(stock.changePercent)');
    });
});
