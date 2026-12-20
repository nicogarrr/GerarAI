import { describe, expect, it } from 'vitest';
import { chunkSymbols, ConcurrencyLimiter, LastGoodStore, mapWithConcurrency, MONITOR_CHUNK_SIZE, Singleflight } from '@/lib/watchlist/monitor-read';

describe('chunkSymbols (lotes pequeños del monitor)', () => {
    it('trocea sin perder símbolos ni duplicar: 47 -> 12+12+12+11, nunca todo-o-nada', () => {
        // 47 en una sola petición era el fallo: un timeout dejaba toda la
        // lista en N/D. Lotes de una página degradan por lote.
        expect(MONITOR_CHUNK_SIZE).toBe(12);
        const symbols = Array.from({ length: 47 }, (_, i) => `S${i}`);
        const chunks = chunkSymbols([...symbols, ' s0 ', '']);
        expect(chunks.map((c) => c.length)).toEqual([12, 12, 12, 11]);
        expect(chunks.flat()).toEqual(symbols);
    });
});

describe('mapWithConcurrency (concurrencia acotada)', () => {
    it('nunca supera el límite en vuelo y conserva el orden', async () => {
        let inFlight = 0;
        let maxInFlight = 0;
        const out = await mapWithConcurrency([1, 2, 3, 4, 5, 6, 7], 3, async (n) => {
            inFlight += 1;
            maxInFlight = Math.max(maxInFlight, inFlight);
            await new Promise((resolve) => setTimeout(resolve, 5));
            inFlight -= 1;
            return n * 2;
        });
        expect(out).toEqual([2, 4, 6, 8, 10, 12, 14]);
        expect(maxInFlight).toBeLessThanOrEqual(3);
        expect(maxInFlight).toBeGreaterThan(1);
    });
});

describe('Singleflight (una lectura por clave en vuelo)', () => {
    it('llamadas concurrentes con la misma clave comparten lectura; otra clave no', async () => {
        const flight = new Singleflight<number>();
        let calls = 0;
        const fn = async () => { const mine = (calls += 1); await new Promise((r) => setTimeout(r, 5)); return mine; };
        const [a, b, c] = await Promise.all([flight.run('A,B', fn), flight.run('A,B', fn), flight.run('C', fn)]);
        expect(a).toBe(b);
        expect(c).not.toBe(a);
        expect(calls).toBe(2);
        // Resuelta la lectura, la clave se libera: nada viejo como vigente.
        await flight.run('A,B', fn);
        expect(calls).toBe(3);
    });

    it('un rechazo también libera la clave', async () => {
        const flight = new Singleflight<number>();
        await expect(flight.run('X', async () => { throw new Error('down'); })).rejects.toThrow('down');
        await expect(flight.run('X', async () => 7)).resolves.toBe(7);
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

describe('ConcurrencyLimiter (ráfaga por fila sin saturar el backend)', () => {
    it('nunca supera el tope en vuelo, la cola avanza FIFO y un rechazo libera su hueco', async () => {
        const limiter = new ConcurrencyLimiter(2);
        let inFlight = 0;
        let maxInFlight = 0;
        const started: number[] = [];
        const job = (n: number) => limiter.run(async () => {
            started.push(n);
            inFlight += 1;
            maxInFlight = Math.max(maxInFlight, inFlight);
            await new Promise((resolve) => setTimeout(resolve, 5));
            inFlight -= 1;
            if (n === 1) throw new Error('down');
            return n;
        });
        const settled = await Promise.allSettled([job(0), job(1), job(2), job(3), job(4)]);
        expect(maxInFlight).toBe(2);
        expect(started).toEqual([0, 1, 2, 3, 4]);
        expect(settled.map((r) => r.status)).toEqual(['fulfilled', 'rejected', 'fulfilled', 'fulfilled', 'fulfilled']);
    });
});
