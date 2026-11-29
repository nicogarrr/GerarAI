import { readFileSync } from 'node:fs';

import { describe, expect, it } from 'vitest';

// Zona táctil del botón «Actualizar estado» del aviso de disponibilidad de
// IA. 18-nov-2026 (390px): pseudo before:-inset-3 sobre el texto (104x20).
// 29-nov-2026 (375px, cuenta Instinct Audit): 116x32 efectivos, aún bajo el
// suelo de 44px de la casa → caja real inline-flex min-h-11 min-w-11 en móvil
// con salida sm:min-h-9 (denso en escritorio); el pseudo se mantiene.

const src = readFileSync('components/ai/AiAvailabilityNotice.tsx', 'utf8');

describe('botón «Actualizar estado»: zona táctil 44×44 en móvil', () => {
    it('caja real min-h-11 min-w-11 en móvil, denso en escritorio', () => {
        expect(src).toContain('inline-flex min-h-11 min-w-11 items-center underline underline-offset-2');
        expect(src).toContain('sm:min-h-9');
    });

    it('sigue siendo un botón type=button deshabilitable mientras comprueba', () => {
        expect(src).toContain('<button type="button" disabled={checking}');
    });
});
