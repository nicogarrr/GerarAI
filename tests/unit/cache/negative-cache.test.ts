import { describe, expect, it } from 'vitest';
import { createNegativeCache } from '@/lib/cache/negative-cache';

function clock(start = 1_000) {
    let t = start;
    return { now: () => t, advance: (ms: number) => { t += ms; } };
}

describe('createNegativeCache', () => {
    it('un miss marcado se recuerda hasta que vence el TTL y luego se vuelve a pedir', () => {
        const c = clock();
        const cache = createNegativeCache(30_000, 10, c.now);
        expect(cache.has('A')).toBe(false);
        cache.mark('A');
        expect(cache.has('A')).toBe(true);
        c.advance(29_999);
        expect(cache.has('A')).toBe(true);
        c.advance(1);
        expect(cache.has('A')).toBe(false);
        expect(cache.size).toBe(0);
    });

    it('las claves son independientes y clear olvida solo la indicada', () => {
        const cache = createNegativeCache(30_000, 10, clock().now);
        cache.mark('A');
        cache.mark('B');
        cache.clear('A');
        expect(cache.has('A')).toBe(false);
        expect(cache.has('B')).toBe(true);
    });

    it('volver a marcar renueva el vencimiento', () => {
        const c = clock();
        const cache = createNegativeCache(1_000, 10, c.now);
        cache.mark('A');
        c.advance(900);
        cache.mark('A');
        c.advance(900);
        expect(cache.has('A')).toBe(true);
    });

    it('TTL 0 o negativo no recuerda nada (desactivada)', () => {
        const cache = createNegativeCache(0, 10, clock().now);
        cache.mark('A');
        expect(cache.has('A')).toBe(false);
        expect(createNegativeCache(-5, 10, clock().now).size).toBe(0);
    });

    it('con el tope lleno purga primero los caducados', () => {
        const c = clock();
        const cache = createNegativeCache(1_000, 2, c.now);
        cache.mark('A');
        cache.mark('B');
        c.advance(1_000);
        cache.mark('C');
        expect(cache.size).toBe(1);
        expect(cache.has('C')).toBe(true);
    });

    it('con el tope lleno y todo vigente descarta el más antiguo, nunca crece', () => {
        const c = clock();
        const cache = createNegativeCache(10_000, 2, c.now);
        cache.mark('A');
        c.advance(1);
        cache.mark('B');
        c.advance(1);
        cache.mark('C');
        expect(cache.size).toBe(2);
        expect(cache.has('A')).toBe(false);
        expect(cache.has('B')).toBe(true);
        expect(cache.has('C')).toBe(true);
    });

    it('re-marcar una clave existente con el tope lleno no expulsa a otra', () => {
        const c = clock();
        const cache = createNegativeCache(10_000, 2, c.now);
        cache.mark('A');
        c.advance(1);
        cache.mark('B');
        c.advance(1);
        cache.mark('B');
        expect(cache.has('A')).toBe(true);
        expect(cache.has('B')).toBe(true);
        expect(cache.size).toBe(2);
    });

    it('re-marcar mueve la clave al final: el siguiente descarte es la otra', () => {
        const c = clock();
        const cache = createNegativeCache(10_000, 2, c.now);
        cache.mark('A');
        c.advance(1);
        cache.mark('B');
        c.advance(1);
        cache.mark('A');
        c.advance(1);
        cache.mark('C');
        expect(cache.has('B')).toBe(false);
        expect(cache.has('A')).toBe(true);
        expect(cache.has('C')).toBe(true);
    });
});
