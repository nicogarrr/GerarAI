import { beforeEach, describe, expect, it, vi } from 'vitest';

const { normalizeResearchBody, researchIdentityHeaders, requestSignal } = vi.hoisted(() => ({
    normalizeResearchBody: vi.fn(),
    researchIdentityHeaders: vi.fn(),
    requestSignal: vi.fn(),
}));
vi.mock('@/lib/auth/research-identity', () => ({ normalizeResearchBody, researchIdentityHeaders }));
vi.mock('@/lib/research/client', () => ({ requestSignal, RESEARCH_TIMEOUTS: { GLOBAL_MS: 1000 } }));
vi.mock('next/navigation', () => ({ redirect: vi.fn() }));

import { checkCompanyIdentity } from '@/lib/actions/company-identity.actions';

const fetchMock = vi.fn();
vi.stubGlobal('fetch', fetchMock);

beforeEach(() => {
    vi.clearAllMocks();
    normalizeResearchBody.mockImplementation(async (body: string | null) => ({ body, contentType: null }));
    researchIdentityHeaders.mockResolvedValue({ authorization: 'firma-test' });
    requestSignal.mockReturnValue(new AbortController().signal);
});

describe('checkCompanyIdentity con cuerpo malformado', () => {
    it('200 con cuerpo no-JSON: null honesto, no rompe el render de /research', async () => {
        fetchMock.mockResolvedValue({
            ok: true,
            json: () => Promise.reject(new SyntaxError('Unexpected token < in JSON')),
        } as unknown as Response);
        await expect(checkCompanyIdentity('MSFT')).resolves.toBeNull();
    });

    it('200 con JSON válido sigue devolviendo el veredicto', async () => {
        const verdict = { ticker: 'MSFT', verified: true, already_in_master: true, reasons: [], sec: null, provider: null, company: null };
        fetchMock.mockResolvedValue({ ok: true, json: () => Promise.resolve(verdict) } as unknown as Response);
        await expect(checkCompanyIdentity('MSFT')).resolves.toEqual(verdict);
    });
});
