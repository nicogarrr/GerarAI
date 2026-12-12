import { readFileSync } from 'node:fs';

import { describe, expect, it } from 'vitest';

// A21 accesibilidad/móvil: iOS Safari hace zoom automático al enfocar un
// campo con fuente < 16 px. El patrón de la app es text-base en móvil y
// sm:text-sm (ui/Input, ui/Textarea, campos artesanales de tesis/DCA).
// Quedaban tres campos sin tamaño propio dentro de contenedores text-sm
// (14 px heredados): la proyección de ahorro de Cartera y los filtros de
// Biblioteca del panel del Cerebro (ticker, autor y el textarea de
// pregunta, que además quedaba a merced de la herencia del diálogo).
describe('A21: campos sin zoom iOS al enfocar', () => {
    it('la proyección de ahorro usa text-base en móvil', () => {
        const src = readFileSync('components/portfolio/SavingsProjection.tsx', 'utf8');
        expect(src).toMatch(/const control = '[^']*text-base[^']*sm:text-sm[^']*'/);
    });

    it('los filtros de Biblioteca del Cerebro usan text-base en móvil', () => {
        const src = readFileSync('components/brain/GlobalBrainPanel.tsx', 'utf8');
        const fields = src.match(/bg-surface-2 p-2 text-base/g) ?? [];
        expect(fields).toHaveLength(3);
    });
});
