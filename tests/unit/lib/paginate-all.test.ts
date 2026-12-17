import { describe, expect, it, vi } from 'vitest';

import { paginateAll } from '@/lib/paginate-all';

/** Backend guionizado: `sizes[i]` es el tamaño de la página i (offset i*pageSize). */
const backend = (sizes: number[], pageSize: number) => {
    const fetchPage = vi.fn(async (offset: number) => {
        const index = offset / pageSize;
        const size = sizes[index] ?? 0;
        return Array.from({ length: size }, (_, i) => `p${index}-i${i}`);
    });
    return fetchPage;
};
const key = (item: string) => item;

describe('paginateAll', () => {
    it('primera página corta: se devuelve tal cual sin pedir más', async () => {
        const fetchPage = backend([2], 5);
        expect(await paginateAll(fetchPage, 5, key)).toEqual(['p0-i0', 'p0-i1']);
        expect(fetchPage).toHaveBeenCalledTimes(1);
    });

    it('primera página vacía: lista vacía sin más llamadas', async () => {
        const fetchPage = backend([], 5);
        expect(await paginateAll(fetchPage, 5, key)).toEqual([]);
        expect(fetchPage).toHaveBeenCalledTimes(1);
    });

    it('varias oleadas: todas las páginas en orden hasta la primera corta', async () => {
        const fetchPage = backend([5, 5, 5, 5, 5, 5, 3], 5);
        const result = await paginateAll(fetchPage, 5, key);
        expect(result).toHaveLength(33);
        expect(result[0]).toBe('p0-i0');
        expect(result[14]).toBe('p2-i4');
        expect(result[32]).toBe('p6-i2');
        // 1 inicial + 4 de la primera oleada + 4 de la segunda (p5 llena, p6 corta)
        expect(fetchPage).toHaveBeenCalledTimes(9);
    });

    it('última página exactamente llena: pide la siguiente (vacía) y no la trata como corta', async () => {
        const fetchPage = backend([5, 5], 5);
        const result = await paginateAll(fetchPage, 5, key);
        expect(result).toHaveLength(10);
        expect(fetchPage).toHaveBeenCalledTimes(5); // 1 + oleada de 4 (offsets 5,10,15,20)
    });

    it('página repetida (backend ignora offset): error, NUNCA lista parcial rotulada como completa', async () => {
        // El backend devuelve siempre el mismo primer elemento; la tercera página
        // sería vacía, así que sin la guarda devolvería contenido duplicado.
        const fetchPage = vi.fn(async (offset: number) => (offset >= 10 ? [] : ['A', 'B', 'C', 'D', 'E']));
        await expect(paginateAll(fetchPage, 5, key)).rejects.toThrow(/página repetida/);
    });

    it('repetición tardía: una página de la segunda oleada que repite otra anterior también lanza error', async () => {
        // La guarda no mira solo la primera oleada: el offset 30 repite el
        // primer elemento del 25. Tras el duplicado vendría una página corta,
        // así que sin la guarda esto terminaría con contenido duplicado
        // rotulado como índice completo.
        const fetchPage = vi.fn(async (offset: number) => {
            if (offset === 30) return ['p5-i0', 'p5-i1', 'p5-i2', 'p5-i3', 'p5-i4'];
            if (offset === 35) return ['p7-i0', 'p7-i1', 'p7-i2'];
            const index = offset / 5;
            return Array.from({ length: 5 }, (_, i) => `p${index}-i${i}`);
        });
        await expect(paginateAll(fetchPage, 5, key)).rejects.toThrow(/página repetida/);
    });

    it('repetición en página corta: la guarda va antes que el cierre por página corta', async () => {
        // Página final corta cuyo primer elemento ya abrió la primera página:
        // si el return de página corta se moviese antes de la guarda, esto
        // devolvería contenido duplicado rotulado como índice completo.
        const fetchPage = vi.fn(async (offset: number) =>
            offset === 0 ? ['A', 'B', 'C', 'D', 'E'] : ['A', 'F'],
        );
        await expect(paginateAll(fetchPage, 5, key)).rejects.toThrow(/página repetida/);
    });

    it('página repetida con mensaje de dominio: sale el del llamador, no el genérico', async () => {
        const fetchPage = vi.fn(async (offset: number) => (offset >= 10 ? [] : ['A', 'B', 'C', 'D', 'E']));
        await expect(paginateAll(fetchPage, 5, key, {
            repeatedPageMessage: 'No se pudo completar el listado de cartas: páginas repetidas.',
        })).rejects.toThrow('No se pudo completar el listado de cartas: páginas repetidas.');
    });

    it('tope durante la paginación: error en cuanto se supera, sin pedir offsets más allá del tope', async () => {
        const offsets: number[] = [];
        const fetchPage = vi.fn(async (offset: number) => {
            offsets.push(offset);
            const index = offset / 5;
            return Array.from({ length: 5 }, (_, i) => `p${index}-i${i}`);
        });
        await expect(paginateAll(fetchPage, 5, key, {
            maxItems: 10,
            maxItemsMessage: 'supera los 10 elementos',
        })).rejects.toThrow('supera los 10 elementos');
        // Primera + sondeo hasta el tope; jamás 15/20 de la oleada completa.
        expect(offsets).toEqual([0, 5, 10]);
    });

    it('exactamente el tope: el sondeo en offset == tope vacío lo confirma y devuelve todo', async () => {
        const fetchPage = backend([5, 5, 0], 5);
        const result = await paginateAll(fetchPage, 5, key, { maxItems: 10 });
        expect(result).toHaveLength(10);
        expect(fetchPage.mock.calls.map(([offset]) => offset)).toEqual([0, 5, 10]);
    });

    it('fallo de red en una oleada: el error viaja, no se traga', async () => {
        const fetchPage = vi.fn(async (offset: number) => {
            if (offset === 0) return ['A', 'B', 'C', 'D', 'E'];
            throw new Error('backend caído');
        });
        await expect(paginateAll(fetchPage, 5, key)).rejects.toThrow('backend caído');
    });
});
