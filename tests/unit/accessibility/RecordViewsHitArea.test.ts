import { readFileSync } from 'node:fs';

import { describe, expect, it } from 'vitest';

// Zona táctil de los enlaces de ticker en RecordViews (medido en prod
// 18-nov-2026 a 390px en /plan: 16 px de alto, paso de 24 px). Mismo
// patrón de la casa que InsiderOperationsView y RiskDashboardView:
// pseudo-elemento before:-inset-y-2 (32 px efectivos, rellena el hueco del
// paso sin tapar al vecino) + -inset-x-1.5. Hay DOS instancias: tabla de
// escritorio y tarjetas móviles (md:hidden) — las dos llevan la expansión.

const src = readFileSync('components/data/RecordViews.tsx', 'utf8');

describe('RecordViews: enlaces de celda con zona táctil ampliada', () => {
    // 29-nov-2026 (375px, prod): la pseudo-expansión sola dejaba «V» en
    // ~20x34px efectivos. Bajo md las dos instancias llevan 44x44 reales con
    // el pseudo desactivado; en md+ se mantiene el pseudo y la tabla densa.
    it('las dos instancias (tabla y tarjetas móviles) llevan before:-inset', () => {
        const hits = src.match(/before:-inset-x-1\.5 before:-inset-y-2 before:content-\[''\]/g) ?? [];
        expect(hits, 'instancias del enlace de celda con expansión').toHaveLength(2);
    });

    it('las dos instancias llevan 44x44 reales bajo md', () => {
        const hits = src.match(/max-md:min-h-11 max-md:min-w-11 max-md:justify-center max-md:before:content-none/g) ?? [];
        expect(hits).toHaveLength(2);
    });

    it('no queda la clase inline sin expansión', () => {
        expect(src).not.toContain('className="font-mono font-semibold text-teal-300 hover:text-teal-200 hover:underline"');
    });
});
