import { describe, expect, it } from 'vitest';
import { paletteListMaxHeight } from '@/lib/search/palette-fit';

describe('A22 paleta: la lista cabe sobre el teclado iOS', () => {
    it('escritorio: techo de 400 px como antes', () => {
        expect(paletteListMaxHeight({ visualHeight: 900, offsetTop: 0, layoutHeight: 900 })).toBe(400);
    });

    it('iPhone vertical con teclado: la lista termina antes del teclado', () => {
        // Layout 844, visible con teclado ~470: antes 55dvh = 464 px de
        // lista desde ~124 px => bajaba a 588, bajo el teclado (470).
        const max = paletteListMaxHeight({ visualHeight: 470, offsetTop: 0, layoutHeight: 844 });
        const dialogTop = 0.08 * 844;
        expect(dialogTop + 56 + max).toBeLessThanOrEqual(470);
        expect(max).toBeGreaterThanOrEqual(96);
    });

    it('sin teclado en móvil no recorta por debajo del techo útil', () => {
        expect(paletteListMaxHeight({ visualHeight: 844, offsetTop: 0, layoutHeight: 844 })).toBe(400);
    });

    it('horizontal bajo (390 px): cabe en pantalla', () => {
        const max = paletteListMaxHeight({ visualHeight: 390, offsetTop: 0, layoutHeight: 390 });
        expect(0.08 * 390 + 56 + max).toBeLessThanOrEqual(390);
    });

    it('suelo de dos filas aunque el hueco sea mínimo', () => {
        expect(paletteListMaxHeight({ visualHeight: 200, offsetTop: 0, layoutHeight: 844 })).toBe(96);
    });

    it('offsetTop del visualViewport cuenta como espacio visible', () => {
        const sinOffset = paletteListMaxHeight({ visualHeight: 470, offsetTop: 0, layoutHeight: 844 });
        const conOffset = paletteListMaxHeight({ visualHeight: 470, offsetTop: 50, layoutHeight: 844 });
        expect(conOffset).toBe(sinOffset + 50);
    });
});
