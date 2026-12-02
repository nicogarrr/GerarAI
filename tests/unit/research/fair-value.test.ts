import { beforeEach, describe, expect, it, vi } from 'vitest';

const researchRequest = vi.fn();
vi.mock('@/lib/research/client', () => ({ researchRequest: (...args: unknown[]) => researchRequest(...args) }));

import { getCanonicalFairValue } from '@/lib/research/fair-value';

const reading = { value: 10, source: 'tesis', label: 'x', publishable: true, as_of: null, thesis_version: 1, stale: false, rule: null, reason: null };

describe('getCanonicalFairValue', () => {
    beforeEach(() => { researchRequest.mockReset(); });

    it('devuelve la lectura del backend', async () => {
        researchRequest.mockResolvedValue(reading);
        await expect(getCanonicalFairValue('AAPL')).resolves.toBe(reading);
    });

    it('pide la ruta canónica con el ticker codificado y sin caché', async () => {
        researchRequest.mockResolvedValue(reading);
        await getCanonicalFairValue('BRK/B x');
        expect(researchRequest).toHaveBeenCalledTimes(1);
        expect(researchRequest).toHaveBeenCalledWith('/api/valuation/BRK%2FB%20x/fair-value', { cache: 'no-store' });
    });

    it.each([null, undefined, 0, '', 'texto', false])('una respuesta no objeto (%s) es lectura fallida', async (bad) => {
        researchRequest.mockResolvedValue(bad);
        await expect(getCanonicalFairValue('AAPL')).resolves.toBeNull();
    });

    it('si el motor no responde devuelve null en vez de lanzar', async () => {
        researchRequest.mockReturnValue(Promise.reject(new Error('boom')));
        const result = await getCanonicalFairValue('FAIL1');
        expect(result).toBeNull();
        expect(researchRequest).toHaveBeenCalledTimes(1);
    });

    it('un value null es respuesta válida y se conserva', async () => {
        const noValue = { ...reading, value: null, reason: 'sin datos' };
        researchRequest.mockResolvedValue(noValue);
        await expect(getCanonicalFairValue('NOVAL')).resolves.toEqual(noValue);
    });
});
