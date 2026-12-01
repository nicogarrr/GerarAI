import { beforeEach, describe, expect, it, vi } from 'vitest';

const researchRequest = vi.hoisted(() => vi.fn<(...args: any[]) => any>());
vi.mock('@/lib/research/client', () => ({ researchRequest }));

import { getCompanyDividends } from '@/lib/research/dividends';

describe('getCompanyDividends', () => {
    beforeEach(() => {
        researchRequest.mockReset();
    });

    it('pide el historial del ticker con su ruta y su timeout', async () => {
        researchRequest.mockResolvedValueOnce({ ticker: 'MSFT', count: 3, dividends: [] });
        const out = await getCompanyDividends('MSFT');
        expect(researchRequest).toHaveBeenCalledWith('/api/companies/MSFT/dividends', { timeoutMs: 14000 });
        expect(out).toEqual({ ticker: 'MSFT', count: 3, dividends: [] });
    });

    it('escapa el ticker dentro de la ruta', async () => {
        researchRequest.mockResolvedValueOnce({ count: 0 });
        await getCompanyDividends('AB&C/1');
        expect(researchRequest).toHaveBeenCalledWith(`/api/companies/${encodeURIComponent('AB&C/1')}/dividends`, { timeoutMs: 14000 });
    });

    it('una lectura fallida devuelve null, no lanza (null = fallo, no "no paga")', async () => {
        researchRequest.mockRejectedValueOnce(new Error('backend caído'));
        await expect(getCompanyDividends('AAPL')).resolves.toBeNull();
    });
});
