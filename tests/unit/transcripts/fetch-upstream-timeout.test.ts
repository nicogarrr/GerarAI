// @vitest-environment node
import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('@/lib/auth/research-identity', () => ({
    researchIdentityHeaders: vi.fn(async () => ({ authorization: 'test' })),
}));

/**
 * Equipo 4 (resiliencia): fetchLatestTranscript y fetchMemoMarkdown eran los
 * dos fetches de servidor sin techo ni catch — un motor colgado dejaba la
 * ruta esperando para siempre y un fallo de red salía como 500 genérico de
 * Next en vez del JSON de error que la UI sabe enseñar.
 */
async function load() {
    process.env.FMP_BACKEND_URL = 'https://backend.test';
    const transcript = await import('@/lib/transcripts/fetch-transcript');
    const memo = await import('@/lib/thesis/fetch-memo');
    return { ...transcript, ...memo };
}

const COPY = {
    notFoundError: 'sin-transcripcion',
    unavailableError: 'no-disponible',
    invalidTickerError: 'ticker-invalido',
    backendDownError: 'backend-caido',
};

beforeEach(() => {
    vi.resetModules();
    vi.unstubAllGlobals();
});

describe('fetchLatestTranscript: techo y fallo de red', () => {
    it('pasa una AbortSignal con plazo al fetch', async () => {
        const fetchMock = vi.fn(async () => ({
            ok: true,
            status: 200,
            json: async () => ({ ticker: 'ASTS', title: 't', period: '', source_url: null, published_at: null, turns: [] }),
        }));
        vi.stubGlobal('fetch', fetchMock);
        const { fetchLatestTranscript } = await load();
        const out = await fetchLatestTranscript({ tickerRaw: 'ASTS', ...COPY });
        expect(out.ok).toBe(true);
        const init = (fetchMock.mock.calls[0] as unknown[])[1] as RequestInit;
        expect(init.signal).toBeInstanceOf(AbortSignal);
    });

    it('un fallo de red devuelve 503 con el copy de backend caído, no un throw', async () => {
        vi.stubGlobal('fetch', vi.fn(async () => { throw new TypeError('fetch failed'); }));
        const { fetchLatestTranscript } = await load();
        const out = await fetchLatestTranscript({ tickerRaw: 'ASTS', ...COPY });
        expect(out.ok).toBe(false);
        if (out.ok) return;
        expect(out.response.status).toBe(503);
        await expect(out.response.json()).resolves.toEqual({ error: 'backend-caido' });
    });

    it('un cuerpo ilegible devuelve 502, no un throw', async () => {
        vi.stubGlobal('fetch', vi.fn(async () => ({
            ok: true,
            status: 200,
            json: async () => { throw new SyntaxError('bad json'); },
        })));
        const { fetchLatestTranscript } = await load();
        const out = await fetchLatestTranscript({ tickerRaw: 'ASTS', ...COPY });
        expect(out.ok).toBe(false);
        if (out.ok) return;
        expect(out.response.status).toBe(502);
    });
});

describe('fetchMemoMarkdown: techo y fallo de red', () => {
    it('pasa una AbortSignal con plazo y un fallo de red es 503 con su copy', async () => {
        const fetchMock = vi.fn(async () => { throw new TypeError('fetch failed'); });
        vi.stubGlobal('fetch', fetchMock);
        const { fetchMemoMarkdown } = await load();
        const out = await fetchMemoMarkdown({
            tickerRaw: 'ASTS',
            query: 'published=1',
            notFoundError: 'sin-memo',
            unavailableError: 'memo-no-disponible',
        });
        expect(out.ok).toBe(false);
        if (out.ok) return;
        expect(out.response.status).toBe(503);
        await expect(out.response.json()).resolves.toEqual({ error: 'memo-no-disponible' });
        const init = (fetchMock.mock.calls[0] as unknown[])[1] as RequestInit;
        expect(init.signal).toBeInstanceOf(AbortSignal);
    });
});
