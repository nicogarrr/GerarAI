import { describe, expect, it } from 'vitest';

import { NEWS_PAGE_MAX, parseNewsPageParam } from '@/lib/news-paging';

/**
 * ?pagina estricto (paginación de noticias y de la ficha): parseInt
 * aceptaba «2abc»/«2.9» como página 2 en silencio; un enlace corrupto
 * debe caer a la primera página, no aterrizar en una no pedida.
 */
describe('parseNewsPageParam', () => {
    it('enteros limpios pasan tal cual, con espacios de borde recortados', () => {
        expect(parseNewsPageParam('1')).toBe(1);
        expect(parseNewsPageParam('2')).toBe(2);
        expect(parseNewsPageParam(' 3 ')).toBe(3);
        expect(parseNewsPageParam('02')).toBe(2);
    });

    it('ausente, vacío o no numérico cae a la primera página', () => {
        expect(parseNewsPageParam(undefined)).toBe(1);
        expect(parseNewsPageParam(null)).toBe(1);
        expect(parseNewsPageParam('')).toBe(1);
        expect(parseNewsPageParam('abc')).toBe(1);
        expect(parseNewsPageParam('0')).toBe(1);
        expect(parseNewsPageParam('-5')).toBe(1);
    });

    it('sufijos, decimales y signos no se cuelan como página válida', () => {
        expect(parseNewsPageParam('2abc')).toBe(1);
        expect(parseNewsPageParam('2.9')).toBe(1);
        expect(parseNewsPageParam('+2')).toBe(1);
        expect(parseNewsPageParam('2e3')).toBe(1);
        expect(parseNewsPageParam('0x10')).toBe(1);
    });

    it('clave repetida: manda la primera, como el resto de searchParams', () => {
        expect(parseNewsPageParam(['3', '4'])).toBe(3);
        expect(parseNewsPageParam(['abc', '4'])).toBe(1);
        expect(parseNewsPageParam([])).toBe(1);
    });

    it('por encima del techo se acota', () => {
        expect(parseNewsPageParam('10000')).toBe(NEWS_PAGE_MAX);
        expect(parseNewsPageParam('99999999999999999999')).toBe(NEWS_PAGE_MAX);
    });
});
