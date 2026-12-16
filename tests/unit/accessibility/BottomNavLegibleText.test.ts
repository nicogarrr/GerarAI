/**
 * Auditoría 18-nov-2026: etiquetas de BottomNav a 12 px con carve-out
 * responsive. A 320 px «Descubrir»/«Watchlist» colisionan a 12 px (medido
 * con captura real; celdas de ~53 px), así que la etiqueta se queda en
 * text-[11px] por debajo de 360 px y sube a text-xs desde 360 px
 * (min-[360px]:text-xs). El área táctil min-h-14 (56 px) no cambia.
 */
import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';

import { describe, expect, it } from 'vitest';

const ROOT = join(__dirname, '..', '..', '..');

function src(path: string): string {
    return readFileSync(join(ROOT, path), 'utf8');
}

describe('sin menú superior duplicado (2026-12-13)', () => {
    it('SectionNav y HubNav no existen y el layout raíz no los monta', () => {
        // El menú superior (Descubrir/Explorar/Panorama/Insider/13F/...)
        // duplicaba la barra lateral; la navegación es única lateral/móvil.
        expect(existsSync(join(ROOT, 'components/layout/SectionNav.tsx'))).toBe(false);
        expect(existsSync(join(ROOT, 'app/(root)/inversores/_components/HubNav.tsx'))).toBe(false);
        expect(src('app/(root)/layout.tsx')).not.toContain('SectionNav');
    });
});

describe('BottomNav: cinco destinos, etiqueta legible y Cerebro fuera de la rejilla', () => {
    it('la etiqueta va a text-xs (12 px) entera, sin truncate ni carve-out de 11 px', () => {
        // «Investigación» se truncaba con ellipsis en la celda de ~72 px.
        // Ahora la barra pinta la etiqueta corta («Investigar», shortLabelKey)
        // entera a 12 px y el nombre completo va en el aria-label.
        const s = src('components/layout/BottomNav.tsx');
        expect(s).toContain('whitespace-nowrap text-[0.8125rem]');
        expect(s).toContain('shortLabelKey');
        expect(s).not.toContain('truncate');
        expect(s).not.toContain('text-[11px]');
    });

    it('la rejilla es de 5 columnas y no incrusta el Cerebro', () => {
        const s = src('components/layout/BottomNav.tsx');
        expect(s).toContain('grid-cols-5');
        expect(s).not.toContain("'cerebro'");
        expect(s).not.toContain('openBrain');
    });

    it('el área táctil min-h-14 (56 px) sigue intacta', () => {
        const s = src('components/layout/BottomNav.tsx');
        expect(s.match(/min-h-14/g)?.length ?? 0).toBeGreaterThanOrEqual(1);
    });
});
