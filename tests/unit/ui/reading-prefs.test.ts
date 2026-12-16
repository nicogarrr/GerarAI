import { describe, expect, it } from 'vitest';

import { inheritedReadingPrefs } from '@/lib/ui/reading-prefs';

describe('herencia de nivel y letra elegidos sin cuenta', () => {
    it('cuenta sin elección hereda lo elegido en la portada (cookie)', () => {
        expect(inheritedReadingPrefs(null, 'principiante', null, 'grande')).toEqual({
            mode: 'principiante',
            textSize: 'grande',
        });
        expect(inheritedReadingPrefs(undefined, 'simple', undefined, 'muy-grande')).toEqual({
            mode: 'principiante',
            textSize: 'muy-grande',
        });
    });

    it('la elección de la cuenta manda: la cookie no se hereda ni la pisa', () => {
        expect(inheritedReadingPrefs('avanzado', 'principiante', 'normal', 'grande')).toEqual({
            mode: null,
            textSize: null,
        });
    });

    it('sin elección en ningún sitio no se inventa ninguna', () => {
        expect(inheritedReadingPrefs(null, null, null, undefined)).toEqual({
            mode: null,
            textSize: null,
        });
        expect(inheritedReadingPrefs(null, 'corrupto', null, 'enorme')).toEqual({
            mode: null,
            textSize: null,
        });
    });

    it('cada preferencia se hereda por separado', () => {
        expect(inheritedReadingPrefs('intermedio', 'principiante', null, 'grande')).toEqual({
            mode: null,
            textSize: 'grande',
        });
    });
});
