// @vitest-environment node
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock('@/lib/research/client', () => ({ researchRequest: mocks.request }));

import { getSotp, sotpVariantParam } from '@/lib/research/sotp';

// Sin mockReset: combinado con un rechazo posterior, tinyspy deja una promesa
// rechazada sin consumir y vitest la reporta aunque getSotp la capture.
beforeEach(() => mocks.request.mockClear());

describe('lote 13: sotpVariantParam', () => {
    it('acepta claves validas, sueltas o en array (searchParams)', () => {
        expect(sotpVariantParam('agents')).toBe('agents');
        expect(sotpVariantParam('user')).toBe('user');
        expect(sotpVariantParam(['example'])).toBe('example');
    });
    it('rechaza valores ajenos, vacios y ausentes', () => {
        expect(sotpVariantParam('bogus')).toBeNull();
        expect(sotpVariantParam([])).toBeNull();
        expect(sotpVariantParam(undefined)).toBeNull();
        expect(sotpVariantParam(null)).toBeNull();
    });
});

describe('lote 13: getSotp', () => {
    it('pide la valoracion del ticker en mayusculas y codificado', async () => {
        mocks.request.mockResolvedValueOnce({ ticker: 'AS TS', available: true, label: 'x', validated: false });
        const r = await getSotp('as ts');
        expect(mocks.request).toHaveBeenCalledWith('/api/valuation/AS%20TS/sotp');
        expect(r?.ticker).toBe('AS TS');
    });
    it('con variante la pasa como query param', async () => {
        mocks.request.mockResolvedValueOnce({ ticker: 'ASTS', available: true, label: 'x', validated: false });
        await getSotp('asts', 'user');
        expect(mocks.request).toHaveBeenCalledWith('/api/valuation/ASTS/sotp?variant=user');
    });
    it('si la peticion falla devuelve null (nunca lanza a la pagina)', async () => {
        mocks.request.mockRejectedValueOnce(new Error('backend caido'));
        expect(await getSotp('ASTS')).toBeNull();
    });
});
