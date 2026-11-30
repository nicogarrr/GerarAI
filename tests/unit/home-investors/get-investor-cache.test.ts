import { beforeEach, describe, expect, it, vi } from 'vitest';

const request = vi.hoisted(() => vi.fn());
const cacheWrapped = vi.hoisted(() => ({ calls: 0 }));
vi.mock('react', async (orig) => {
    const actual = await orig<typeof import('react')>();
    // `cache` real solo deduplica dentro de una petición RSC: aquí se sustituye
    // por una memoización por argumento para probar que getInvestor la usa.
    return {
        ...actual,
        cache: <T extends (...a: never[]) => unknown>(fn: T) => {
            cacheWrapped.calls += 1;
            const memo = new Map<unknown, unknown>();
            return ((...args: unknown[]) => {
                if (!memo.has(args[0])) memo.set(args[0], (fn as unknown as (...a: unknown[]) => unknown)(...args));
                return memo.get(args[0]);
            }) as unknown as T;
        },
    };
});
vi.mock('@/lib/research/client', () => ({ researchRequest: request }));
vi.mock('@/lib/i18n/server', () => ({ getT: async () => (key: string) => key }));
vi.mock('@/lib/research/backend-error-locale', () => ({ backendMessageForRequest: async (s: string) => s }));

import { getInvestor } from '@/lib/actions/investors.actions';
import { AppError } from '@/lib/types/errors';

beforeEach(() => { request.mockReset(); });

describe('getInvestor con cache()', () => {
    it('la función se envolvió en cache() al cargar el módulo', () => {
        expect(cacheWrapped.calls).toBeGreaterThan(0);
    });

    it('dos lecturas del mismo slug (metadata + página) hacen una sola petición', async () => {
        request.mockResolvedValue({ slug: 'buffett' });
        const [a, b] = await Promise.all([getInvestor('buffett'), getInvestor('buffett')]);
        expect(a).toEqual({ slug: 'buffett' });
        expect(b).toBe(a);
        expect(request).toHaveBeenCalledTimes(1);
        expect(request).toHaveBeenCalledWith('/api/investors/buffett', { fast: true });
    });

    it('slugs distintos no comparten resultado y se codifican', async () => {
        request.mockImplementation(async (path: string) => ({ path }));
        const a = await getInvestor('a/b');
        const b = await getInvestor('c');
        expect(a).toEqual({ path: '/api/investors/a%2Fb' });
        expect(b).toEqual({ path: '/api/investors/c' });
        expect(request).toHaveBeenCalledTimes(2);
    });

    it('un 404 real sigue siendo null (también cacheado) y otros errores se propagan', async () => {
        request.mockRejectedValueOnce(new AppError('missing', 'RESEARCH_API_ERROR', 404));
        expect(await getInvestor('nadie')).toBeNull();
        expect(await getInvestor('nadie')).toBeNull();
        expect(request).toHaveBeenCalledTimes(1);
        const boom = new AppError('down', 'RESEARCH_API_ERROR', 503);
        request.mockRejectedValueOnce(boom);
        await expect(getInvestor('caido')).rejects.toBe(boom);
        const auth = new AppError('sesion', 'AUTH_ERROR', 404);
        request.mockRejectedValueOnce(auth);
        await expect(getInvestor('auth')).rejects.toBe(auth);
    });
});
