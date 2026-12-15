import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

// La ficha no es montable en vitest: se guarda por inspección estructural
// (mismo patrón que ficha-back-link-mobile-only.test.ts).
const page = readFileSync('app/(root)/research/[ticker]/page.tsx', 'utf8');

describe('ficha Resumen: jerarquía sin títulos duplicados ni columna muerta (QA 15-dic-2026)', () => {
    it('las secciones de pestaña no llevan aria-label que repite el h2 homónimo', () => {
        // <section aria-label={section.title}> + <h2>{section.title}</h2>
        // anunciaba cada título de sección dos veces en el árbol de
        // accesibilidad. El h2 ya nombra la sección.
        const wrapper = page.split('\n').find((line) => line.includes('<section') && line.includes('id={section.id}'));
        expect(wrapper).toBeDefined();
        expect(wrapper).not.toContain('aria-label');
        expect(wrapper).toContain('tabIndex={-1}');
    });

    it('la segunda columna del grid tesis/posición solo existe cuando hay posición', () => {
        // CompanyPositionPanel devuelve null sin posición y xl:grid-cols-2
        // dejaba media columna muerta entre «Última tesis» y el Vistazo
        // (hueco medido en prod a 1280px, 15 dic 2026).
        expect(page).toContain("holdingContext.status !== 'not_held'");
        const grid = page.split('\n').find((line) => line.includes('grid grid-cols-1 gap-6') && line.includes('not_held'));
        expect(grid).toBeDefined();
        expect(grid).toContain('xl:grid-cols-2');
        const panelLine = page.split('\n').find((line) => line.includes('<CompanyPositionPanel'));
        expect(panelLine).toBeDefined();
        expect(panelLine).toContain('not_held');
    });
});
