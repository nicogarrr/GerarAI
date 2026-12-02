import { beforeEach, describe, expect, it, vi } from 'vitest';

const { normalizeResearchBody, researchIdentityHeaders, requestSignal, redirect } = vi.hoisted(() => ({
    normalizeResearchBody: vi.fn(),
    researchIdentityHeaders: vi.fn(),
    requestSignal: vi.fn(),
    redirect: vi.fn(),
}));
vi.mock('@/lib/auth/research-identity', () => ({ normalizeResearchBody, researchIdentityHeaders }));
vi.mock('@/lib/research/client', () => ({ requestSignal, RESEARCH_TIMEOUTS: { GLOBAL_MS: 1000 } }));
vi.mock('next/navigation', () => ({
    redirect: redirect.mockImplementation((url: string) => {
        throw new Error(`NEXT_REDIRECT:${url}`);
    }),
}));

import { checkCompanyIdentity, openVerifiedFicha } from '@/lib/actions/company-identity.actions';

const fetchMock = vi.fn();
vi.stubGlobal('fetch', fetchMock);

const okJson = (body: unknown) => ({ ok: true, json: () => Promise.resolve(body) }) as unknown as Response;

beforeEach(() => {
    vi.clearAllMocks();
    normalizeResearchBody.mockImplementation(async (body: string | null) => ({ body, contentType: null }));
    researchIdentityHeaders.mockResolvedValue({ authorization: 'firma-test' });
    requestSignal.mockReturnValue(new AbortController().signal);
});

describe('checkCompanyIdentity', () => {
    it('normaliza el ticker en la URL: recorta, pasa a mayúsculas y codifica', async () => {
        fetchMock.mockResolvedValue(okJson({ verified: true }));
        await checkCompanyIdentity(' brk b ');
        const url = String(fetchMock.mock.calls[0][0]);
        expect(url).toContain('ticker=BRK%20B');
        expect(url).not.toContain('brk');
    });

    it('firma la petición con la identidad y GET no lleva Content-Type', async () => {
        fetchMock.mockResolvedValue(okJson({ verified: true }));
        await checkCompanyIdentity('MSFT');
        expect(researchIdentityHeaders).toHaveBeenCalledWith(
            expect.objectContaining({ method: 'GET', path: expect.stringContaining('/api/companies/identity-verification') }),
        );
        const init = fetchMock.mock.calls[0][1] as RequestInit;
        const headers = init.headers as Record<string, string>;
        expect(headers.authorization).toBe('firma-test');
        expect(headers['Content-Type']).toBeUndefined();
        expect(init.cache).toBe('no-store');
    });

    it('red caída (fetch rechaza): devuelve null, no rompe el render', async () => {
        fetchMock.mockRejectedValue(new Error('ECONNREFUSED'));
        await expect(checkCompanyIdentity('MSFT')).resolves.toBeNull();
    });

    it('respuesta no-ok del backend: null (el CTA no se ofrece sin veredicto)', async () => {
        fetchMock.mockResolvedValue({ ok: false, status: 500 } as Response);
        await expect(checkCompanyIdentity('MSFT')).resolves.toBeNull();
    });

    it('respuesta ok: devuelve el veredicto tal cual lo manda el backend', async () => {
        const verdict = {
            ticker: 'MSFT', verified: false, already_in_master: false,
            reasons: ['sin doble coincidencia'], sec: null,
            provider: { ticker: 'MSFT', name: 'Microsoft', exchange: 'NASDAQ', country: 'US', currency: 'USD' },
            company: null,
        };
        fetchMock.mockResolvedValue(okJson(verdict));
        await expect(checkCompanyIdentity('MSFT')).resolves.toEqual(verdict);
    });
});

describe('openVerifiedFicha', () => {
    it('pide la creación con el ticker normalizado y redirige a la ficha codificada', async () => {
        fetchMock.mockResolvedValue(okJson({}));
        await expect(openVerifiedFicha(' msft ')).rejects.toThrow('NEXT_REDIRECT:/research/MSFT');
        const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
        expect(url).toContain('/api/companies/verify-identity');
        expect(init.method).toBe('POST');
        expect(init.body).toBe(JSON.stringify({ ticker: 'MSFT' }));
        expect((init.headers as Record<string, string>)['Content-Type']).toBe('application/json');
        expect(researchIdentityHeaders).toHaveBeenCalledWith(expect.objectContaining({ method: 'POST' }));
    });

    it('aunque el POST falle, redirige: la URL renderiza el estado honesto', async () => {
        fetchMock.mockRejectedValue(new Error('timeout'));
        await expect(openVerifiedFicha('AAPL')).rejects.toThrow('NEXT_REDIRECT:/research/AAPL');
    });

    it('caracteres especiales van codificados en la URL de destino', async () => {
        fetchMock.mockResolvedValue(okJson({}));
        await expect(openVerifiedFicha('foo/bar')).rejects.toThrow('NEXT_REDIRECT:/research/FOO%2FBAR');
    });
});
