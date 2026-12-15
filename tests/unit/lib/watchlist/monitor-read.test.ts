import { describe, expect, it } from 'vitest';
import { chunkSymbols, LastGoodStore } from '@/lib/watchlist/monitor-read';

describe('chunkSymbols (tope de 60 del monitor)', () => {
    it('trocea sin perder símbolos ni duplicar: 121 -> 60+60+1', () => {
        const symbols = Array.from({ length: 121 }, (_, i) => `S${i}`);
        const chunks = chunkSymbols([...symbols, ' s0 ', '']);
        expect(chunks.map((c) => c.length)).toEqual([60, 60, 1]);
        expect(chunks.flat()).toEqual(symbols);
    });
});

describe('LastGoodStore (refresco que no borra la lista)', () => {
    it('sirve el último bueno dentro del TTL y nada después', () => {
        const store = new LastGoodStore<string[]>(50, 600_000);
        store.set('u1', ['AAPL'], 1_000);
        expect(store.get('u1', 601_000)).toEqual(['AAPL']);
        expect(store.get('u1', 601_001)).toBeNull();
        expect(store.get('otro', 1_000)).toBeNull();
    });

    it('getEntry devuelve la fecha de la copia para servirla fechada', () => {
        const store = new LastGoodStore<string>(50, 600_000);
        store.set('ASTS', 'valor', 123_000);
        expect(store.getEntry('ASTS', 124_000)).toEqual({ value: 'valor', at: 123_000 });
        expect(store.getEntry('ASTS', 723_001)).toBeNull();
    });

    it('delete tras mutación y tope de entradas', () => {
        const store = new LastGoodStore<number>(2, 600_000);
        store.set('a', 1, 0);
        store.set('b', 2, 0);
        store.set('c', 3, 0);
        expect(store.get('a', 0)).toBeNull();
        store.delete('b');
        expect(store.get('b', 0)).toBeNull();
        expect(store.get('c', 0)).toBe(3);
    });
});
