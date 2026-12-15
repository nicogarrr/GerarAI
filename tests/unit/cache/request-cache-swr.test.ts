import { afterEach, describe, expect, it, vi } from 'vitest';
import { RequestCache } from '@/lib/cache/requestCache';

/**
 * P1 rendimiento Investigación/Mercados: stale-while-revalidate +
 * precálculo (refresh-ahead) opt-in en RequestCache. Sin opciones, el
 * comportamiento de siempre no cambia (caducado = esperar la carga).
 */

function deferred<T>() {
    let resolve!: (value: T) => void;
    let reject!: (error: unknown) => void;
    const promise = new Promise<T>((res, rej) => { resolve = res; reject = rej; });
    return { promise, resolve, reject };
}

afterEach(() => {
    vi.useRealTimers();
});

describe('RequestCache stale-while-revalidate', () => {
    it('caducado dentro de la ventana stale: sirve el anterior al instante y refresca en fondo', async () => {
        vi.useFakeTimers();
        const cache = new RequestCache();
        const refresh = deferred<string>();
        const load = vi.fn()
            .mockResolvedValueOnce('viejo')
            .mockReturnValueOnce(refresh.promise);
        const opts = { staleSeconds: 600, refreshAheadRatio: 0.8 };

        await expect(cache.get('k', load, 60, opts)).resolves.toBe('viejo');
        vi.advanceTimersByTime(61_000);
        // No espera al refresco: devuelve el stale con la carga en vuelo.
        await expect(cache.get('k', load, 60, opts)).resolves.toBe('viejo');
        expect(load).toHaveBeenCalledTimes(2);
        // Single-flight: otra lectura stale no lanza un segundo refresco.
        await expect(cache.get('k', load, 60, opts)).resolves.toBe('viejo');
        expect(load).toHaveBeenCalledTimes(2);

        refresh.resolve('nuevo');
        await vi.advanceTimersByTimeAsync(0);
        await expect(cache.get('k', load, 60, opts)).resolves.toBe('nuevo');
        expect(load).toHaveBeenCalledTimes(2);
    });

    it('precálculo: al 80% del TTL una lectura fresca dispara el refresco antes de caducar', async () => {
        vi.useFakeTimers();
        const cache = new RequestCache();
        const refresh = deferred<string>();
        const load = vi.fn()
            .mockResolvedValueOnce('v1')
            .mockReturnValueOnce(refresh.promise);
        const opts = { staleSeconds: 600, refreshAheadRatio: 0.8 };

        await cache.get('k', load, 60, opts);
        vi.advanceTimersByTime(47_000);
        await expect(cache.get('k', load, 60, opts)).resolves.toBe('v1');
        expect(load).toHaveBeenCalledTimes(1);
        vi.advanceTimersByTime(2_000); // 49 s > 48 s (80% de 60)
        await expect(cache.get('k', load, 60, opts)).resolves.toBe('v1');
        expect(load).toHaveBeenCalledTimes(2);
        refresh.resolve('v2');
        await vi.advanceTimersByTimeAsync(0);
        await expect(cache.get('k', load, 60, opts)).resolves.toBe('v2');
    });

    it('si el refresco de fondo falla se conserva el stale; agotada la ventana se espera y propaga', async () => {
        vi.useFakeTimers();
        const cache = new RequestCache();
        const load = vi.fn()
            .mockResolvedValueOnce('bueno')
            .mockRejectedValueOnce(new Error('caido'))
            .mockRejectedValueOnce(new Error('caido otra vez'))
            .mockRejectedValueOnce(new Error('sigue caido'));
        const opts = { staleSeconds: 600 };

        await cache.get('k', load, 60, opts);
        vi.advanceTimersByTime(61_000);
        await expect(cache.get('k', load, 60, opts)).resolves.toBe('bueno');
        await vi.advanceTimersByTimeAsync(0);
        // El fallo de fondo no borró el stale.
        await expect(cache.get('k', load, 60, opts)).resolves.toBe('bueno');

        vi.advanceTimersByTime(600_000); // fuera de TTL + stale
        await expect(cache.get('k', load, 60, opts)).rejects.toThrow('sigue caido');
    });

    it('validate=false en fondo no pisa el dato bueno; en primer plano no se guarda', async () => {
        vi.useFakeTimers();
        const cache = new RequestCache();
        const opts = { staleSeconds: 600, validate: (v: string) => v !== 'degradado' };
        const load = vi.fn()
            .mockResolvedValueOnce('bueno')
            .mockResolvedValueOnce('degradado')
            .mockResolvedValueOnce('recuperado');

        await cache.get('k', load, 60, opts);
        vi.advanceTimersByTime(61_000);
        await expect(cache.get('k', load, 60, opts)).resolves.toBe('bueno');
        await vi.advanceTimersByTimeAsync(0);
        // Sigue sirviendo el bueno y reintenta el recálculo.
        await expect(cache.get('k', load, 60, opts)).resolves.toBe('bueno');
        await vi.advanceTimersByTimeAsync(0);
        await expect(cache.get('k', load, 60, opts)).resolves.toBe('recuperado');
        expect(load).toHaveBeenCalledTimes(3);

        const cold = new RequestCache();
        const coldLoad = vi.fn(async () => 'degradado');
        await expect(cold.get('x', coldLoad, 60, opts)).resolves.toBe('degradado');
        await cold.get('x', coldLoad, 60, opts);
        expect(coldLoad).toHaveBeenCalledTimes(2);
    });

    it('el TTL corre desde que el dato llega, no desde que se pide', async () => {
        vi.useFakeTimers();
        const cache = new RequestCache();
        const slow = deferred<string>();
        const load = vi.fn().mockReturnValueOnce(slow.promise).mockResolvedValue('segundo');
        const first = cache.get('k', load, 60);
        vi.advanceTimersByTime(50_000); // la carga tarda 50 s
        slow.resolve('primero');
        await expect(first).resolves.toBe('primero');
        vi.advanceTimersByTime(59_000); // 59 s desde la llegada: aún fresco
        await expect(cache.get('k', load, 60)).resolves.toBe('primero');
        expect(load).toHaveBeenCalledTimes(1);
    });

    it('sin opciones no hay SWR: caducado espera la carga (comportamiento de siempre)', async () => {
        vi.useFakeTimers();
        const cache = new RequestCache();
        const refresh = deferred<string>();
        const load = vi.fn().mockResolvedValueOnce('viejo').mockReturnValueOnce(refresh.promise);
        await cache.get('k', load, 60);
        vi.advanceTimersByTime(61_000);
        let settled = false;
        const pending = cache.get('k', load, 60).then((v) => { settled = true; return v; });
        await vi.advanceTimersByTimeAsync(0);
        expect(settled).toBe(false);
        refresh.resolve('nuevo');
        await expect(pending).resolves.toBe('nuevo');
    });

    it('clearExpired respeta la ventana stale y purga al agotarla', async () => {
        vi.useFakeTimers();
        const cache = new RequestCache();
        const load = vi.fn(async () => 'v');
        await cache.get('swr', load, 60, { staleSeconds: 600 });
        await cache.get('plain', load, 60);
        vi.advanceTimersByTime(121_000);
        cache.clearExpired(120);
        const internal = (cache as unknown as { cache: Map<string, unknown> }).cache;
        expect(internal.has('plain')).toBe(false);
        expect(internal.has('swr')).toBe(true);
        vi.advanceTimersByTime(600_000);
        cache.clearExpired(120);
        expect(internal.has('swr')).toBe(false);
    });

    it('invalidate durante el refresco de fondo no repuebla la caché', async () => {
        vi.useFakeTimers();
        const cache = new RequestCache();
        const refresh = deferred<string>();
        const load = vi.fn()
            .mockResolvedValueOnce('viejo')
            .mockReturnValueOnce(refresh.promise)
            .mockResolvedValueOnce('tras-invalidate');
        const opts = { staleSeconds: 600 };
        await cache.get('k', load, 60, opts);
        vi.advanceTimersByTime(61_000);
        await expect(cache.get('k', load, 60, opts)).resolves.toBe('viejo');
        cache.invalidate('k');
        refresh.resolve('obsoleto');
        await vi.advanceTimersByTimeAsync(0);
        await expect(cache.get('k', load, 60, opts)).resolves.toBe('tras-invalidate');
    });
});

describe('RequestCache acotada (P5: memoria del proceso)', () => {
    it('al superar el tope expulsa la entrada menos reciente y el tamaño no crece', async () => {
        const cache = new RequestCache(3);
        const load = vi.fn(async () => 'v');
        for (const key of ['k1', 'k2', 'k3', 'k4']) {
            await cache.get(key, load, 60);
        }
        expect(cache.size).toBe(3);
        expect(load).toHaveBeenCalledTimes(4);
        // k2..k4 siguen en caché (hit, sin recarga); k1 fue expulsada.
        await cache.get('k4', load, 60);
        await cache.get('k2', load, 60);
        expect(load).toHaveBeenCalledTimes(4);
        await cache.get('k1', load, 60);
        expect(load).toHaveBeenCalledTimes(5);
        expect(cache.size).toBe(3);
    });

    it('un hit refresca la recencia: lo usado no se expulsa antes que lo frío', async () => {
        const cache = new RequestCache(3);
        const load = vi.fn(async () => 'v');
        for (const key of ['k1', 'k2', 'k3']) {
            await cache.get(key, load, 60);
        }
        await cache.get('k1', load, 60); // hit: k1 pasa a ser la más reciente
        await cache.get('k4', load, 60); // expulsa k2, no k1
        const internal = (cache as unknown as { cache: Map<string, unknown> }).cache;
        expect(internal.has('k1')).toBe(true);
        expect(internal.has('k2')).toBe(false);
        expect(internal.has('k4')).toBe(true);
    });

    it('invalidatePrefix tira solo las claves del prefijo, también en vuelo', async () => {
        const cache = new RequestCache();
        const load = vi.fn(async () => 'v');
        await cache.get('alerts:user:u1:inbox:0:true', load, 60);
        await cache.get('alerts:user:u1:open-count', load, 60);
        await cache.get('alerts:user:u2:inbox:0:true', load, 60);
        cache.invalidatePrefix('alerts:user:u1:');
        expect(cache.size).toBe(1);
        await cache.get('alerts:user:u1:inbox:0:true', load, 60);
        await cache.get('alerts:user:u2:inbox:0:true', load, 60);
        expect(load).toHaveBeenCalledTimes(4);
    });

    it('un tope inválido cae al defecto acotado y la caché sigue funcionando', async () => {
        const cache = new RequestCache(0);
        const load = vi.fn(async () => 'v');
        await cache.get('k', load, 60);
        await cache.get('k', load, 60);
        expect(load).toHaveBeenCalledTimes(1);
        expect(cache.size).toBe(1);
    });
});
