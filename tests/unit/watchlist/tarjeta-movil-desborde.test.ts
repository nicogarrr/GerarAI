import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

// Guardia de regresión (retest móvil 19-dic-2026, Watchlist 7,0 a ~390 px):
// tarjeta en dos columnas densas con texto cortado en el borde derecho.
// La rejilla de 2 columnas se mantiene (decisión 3-dic: una métrica por
// línea ocupaba media pantalla); lo que faltaba era que cada celda de
// métrica pudiera encoger y envolver dentro de su columna: sin min-w-0 el
// contenido empujaba fuera de la tarjeta y el main (overflow-x-clip) lo
// cortaba. En xl la tabla queda como antes. Desde la tarjeta compacta
// <sm (20-dic-2026) las métricas secundarias van `hidden sm:block`: la
// guardia acepta ambas formas y sigue exigiendo encoger/envolver a todas.
const page = readFileSync('app/(root)/watchlist/page.tsx', 'utf8');

describe('tarjeta móvil de Watchlist sin desborde', () => {
    it('toda celda de métrica encoge y envuelve bajo xl', () => {
        const cells = page.match(/<TableCell[^>]*className="(?:block|hidden) [^"]*"/g) ?? [];
        expect(cells.length).toBeGreaterThanOrEqual(10);
        for (const cell of cells) {
            expect(cell, cell).toContain('min-w-0');
            expect(cell, cell).toContain('max-xl:wrap-anywhere');
            expect(cell, cell).toContain('xl:table-cell');
        }
    });

    it('nombre de empresa entero en móvil, truncado solo en tabla xl', () => {
        expect(page).toContain('items-center max-xl:wrap-anywhere xl:truncate text-lg font-bold');
        // Zona táctil del enlace intacta (contrato de InlineLinkHitArea).
        expect(page).toContain('-mr-5 pr-5 xl:-mr-0 xl:pr-0');
    });

    it('más aire vertical entre métricas, mismas dos columnas', () => {
        expect(page.match(/grid grid-cols-2 gap-x-3 gap-y-3/g)).toHaveLength(2);
        expect(page).not.toContain('grid-cols-2 gap-x-3 gap-y-2');
    });

    it('badges de la tarjeta no exceden su columna', () => {
        expect(page).toContain('block w-fit max-w-full wrap-anywhere rounded');
        expect(page).toContain('className="max-w-full wrap-anywhere border-gray-700 px-2.5 py-1 font-mono');
    });
});
