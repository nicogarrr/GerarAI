import { describe, expect, it } from 'vitest';

import {
    FICHA_NEWS_SHOW_MORE_DESKTOP,
    FICHA_NEWS_SHOW_MORE_MOBILE,
    fichaNewsHiddenCount,
    fichaNewsVisibleCount,
} from '@/lib/ficha-news-display';

// Corte inicial del «Ver más» de noticias en la ficha (item 3, ficha de
// 13.656 px medida en prod 2026-12-07). Los literales 3 y 5 fijan el trato con
// el piloto y amarran las clases CSS literales n+4 / n+6 de
// FichaNewsShowMore.tsx (Tailwind no puede generar clases interpoladas).
describe('corte «Ver más» de noticias en ficha', () => {
    it('móvil muestra 3 filas de entrada y desktop 5', () => {
        expect(FICHA_NEWS_SHOW_MORE_MOBILE).toBe(3);
        expect(FICHA_NEWS_SHOW_MORE_DESKTOP).toBe(5);
    });

    it('visibleCount recorta al cap según el ancho', () => {
        expect(fichaNewsVisibleCount(10, false)).toBe(3);
        expect(fichaNewsVisibleCount(10, true)).toBe(5);
        expect(fichaNewsVisibleCount(4, false)).toBe(3);
        expect(fichaNewsVisibleCount(4, true)).toBe(4);
    });

    it('visibleCount nunca es negativo ni supera el total', () => {
        expect(fichaNewsVisibleCount(0, false)).toBe(0);
        expect(fichaNewsVisibleCount(2, false)).toBe(2);
        expect(fichaNewsVisibleCount(2, true)).toBe(2);
    });

    it('hiddenCount cuenta lo que queda tras el corte', () => {
        expect(fichaNewsHiddenCount(10, false)).toBe(7);
        expect(fichaNewsHiddenCount(10, true)).toBe(5);
    });

    it('un total negativo (dato corrupto) nunca produce conteos negativos', () => {
        expect(fichaNewsVisibleCount(-1, false)).toBe(0);
        expect(fichaNewsVisibleCount(-1, true)).toBe(0);
        expect(fichaNewsHiddenCount(-1, false)).toBe(0);
    });

    it('hiddenCount es 0 cuando no hay «Ver más» que dar', () => {
        expect(fichaNewsHiddenCount(3, false)).toBe(0);
        expect(fichaNewsHiddenCount(5, true)).toBe(0);
        expect(fichaNewsHiddenCount(0, true)).toBe(0);
    });
});
