import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

const src = (p: string) => readFileSync(p, 'utf8');

// A21 móvil/flujos: el ancho no dice si hay dedo. Un teléfono en horizontal
// (~844 px) y una tablet en vertical (768-820 px) superan sm/md, así que el
// patrón text-base + sm:text-sm dejaba los campos a 14 px (zoom iOS al
// enfocar, también en horizontal) y min-h-11 + sm:min-h-0/8/9/10 dejaba los
// objetivos a 32-40 px. La corrección es por puntero, no por ancho.
describe('puntero grueso: sin zoom iOS y objetivos de 44 px a cualquier ancho', () => {
    it('globals.css fija 16 px y 44 px solo con puntero grueso, sin capa', () => {
        const css = src('app/globals.css');
        const start = css.indexOf('Puntero grueso = dedo');
        expect(start).toBeGreaterThan(-1);
        const block = css.slice(start, css.indexOf('/* Market News Component Styles */', start));
        expect(block).toContain('@media (pointer: coarse)');
        expect(block).toContain('font-size: max(16px, 1em)');
        expect(block).toContain('min-height: 44px');
        // Checkbox/radio fuera: su tamaño lo manda el label que los envuelve.
        expect(block).toContain(':not([type="checkbox"])');
        expect(block).toContain(':not([type="radio"])');
        // Sin capa: debe ganar a las utilidades sm:/md: de cada componente.
        // La regla de <summary> de la capa base (padding) sigue existiendo.
        expect(css).toContain('@media (pointer: coarse) {\n        summary {');
    });

    it('los selectores DCA de Ajustes ya no heredan 14 px de su label', () => {
        const form = src('components/settings/DcaAlertsForm.tsx');
        const selectLines = form.split('\n').filter((line) => line.includes('<select'));
        expect(selectLines.length).toBe(2);
        for (const line of selectLines) expect(line).toContain('text-base');
    });

    it('la lista de pestañas de Biblioteca puede crecer a 44 px sin desbordar', () => {
        const page = src('app/(root)/knowledge/page.tsx');
        expect(page).not.toContain('sm:h-9');
        expect(page).toMatch(/<TabsList[\s\S]{0,200}className="h-auto[^"]*sm:min-h-9/);
    });
});
