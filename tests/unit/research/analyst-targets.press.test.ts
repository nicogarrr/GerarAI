import { beforeEach, describe, expect, it, vi } from 'vitest';

const { researchRequest } = vi.hoisted(() => ({ researchRequest: vi.fn() }));
vi.mock('@/lib/research/client', () => ({ researchRequest }));

import { getAnalystConsensus, getAnalystTargets } from '@/lib/research/analyst-targets';

beforeEach(() => { vi.clearAllMocks(); });

describe('getAnalystConsensus (resumen y vistazo rápido, sin prensa)', () => {
    it('no pide press=1 y usa el timeout corto', async () => {
        researchRequest.mockResolvedValue({ status: 'available' });
        await getAnalystConsensus('CNS1');
        expect(researchRequest).toHaveBeenCalledTimes(1);
        const [url, options] = researchRequest.mock.calls[0];
        expect(url).toBe('/api/companies/CNS1/analyst-targets');
        expect(url).not.toContain('press');
        expect(url).not.toContain('?');
        expect(options).toEqual({ timeoutMs: 6000 });
    });

    it('codifica el símbolo y devuelve la respuesta tal cual', async () => {
        const payload = { status: 'available', rows: [] };
        researchRequest.mockResolvedValue(payload);
        expect(await getAnalystConsensus('BRK/B')).toBe(payload);
        expect(researchRequest.mock.calls[0][0]).toBe('/api/companies/BRK%2FB/analyst-targets');
    });

    it('un fallo del motor da null, nunca un dato inventado', async () => {
        researchRequest.mockRejectedValue(new Error('boom'));
        expect(await getAnalystConsensus('CNS2')).toBeNull();
    });
});

describe('getAnalystTargets (alias del fetcher único, sin prensa)', () => {
    it('es el mismo fetcher: no pide press=1 y usa el timeout corto', async () => {
        researchRequest.mockResolvedValue({ status: 'available' });
        await getAnalystTargets('TGT1');
        const [url, options] = researchRequest.mock.calls[0];
        expect(url).toBe('/api/companies/TGT1/analyst-targets');
        expect(url).not.toContain('press');
        expect(options).toEqual({ timeoutMs: 6000 });
    });

    it('un fallo del motor da null', async () => {
        researchRequest.mockRejectedValue(new Error('boom'));
        expect(await getAnalystTargets('TGT2')).toBeNull();
    });
});
