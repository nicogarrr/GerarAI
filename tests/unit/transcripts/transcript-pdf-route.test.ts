// @vitest-environment node
import { NextRequest } from 'next/server';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const buildPdf = vi.hoisted(() => vi.fn(async () => Buffer.from('%PDF-fake')));

vi.mock('@/lib/auth/require-user', () => ({
    requireAuthenticatedUser: vi.fn(async () => ({ id: 'user-1', email: 'ana@example.com' })),
}));
vi.mock('@/lib/auth/research-identity', () => ({
    researchIdentityHeaders: vi.fn(async () => ({ authorization: 'test' })),
}));
vi.mock('@/lib/transcripts/transcript-pdf', () => ({
    buildTranscriptPdf: buildPdf,
}));

const SECRET = 'synthetic-secret-for-tests-0123456789abcdef';

function req(ticker: string, cookie?: string): NextRequest {
    return new NextRequest(`https://gerarai.test/api/transcripts/${ticker}/pdf`, {
        headers: cookie ? { cookie } : {},
    });
}

function stubFetch(upstream: { status: number; body?: unknown }) {
    vi.stubGlobal('fetch', vi.fn(async () => ({
        ok: upstream.status >= 200 && upstream.status < 300,
        status: upstream.status,
        json: async () => upstream.body ?? {},
    })));
}

async function loadRoute(backendUrl: string | undefined) {
    if (backendUrl === undefined) delete process.env.FMP_BACKEND_URL;
    else process.env.FMP_BACKEND_URL = backendUrl;
    process.env.RESEARCH_AUTH_SECRET = SECRET;
    return import('@/app/api/transcripts/[ticker]/pdf/route');
}

beforeEach(() => {
    vi.resetModules();
    vi.unstubAllGlobals();
    buildPdf.mockClear();
});

describe('GET /api/transcripts/[ticker]/pdf: copy por idioma', () => {
    it('404 sin cookie: espanol', async () => {
        stubFetch({ status: 404 });
        const { GET } = await loadRoute('https://backend.test');
        const res = await GET(req('ASTS'), { params: Promise.resolve({ ticker: 'ASTS' }) });
        expect(res.status).toBe(404);
        await expect(res.json()).resolves.toEqual({ error: 'Aún no hay ninguna transcripción de este ticker' });
    });
    it('404 con cookie en: ingles', async () => {
        stubFetch({ status: 404 });
        const { GET } = await loadRoute('https://backend.test');
        const res = await GET(req('ASTS', 'gerarai_locale=en'), { params: Promise.resolve({ ticker: 'ASTS' }) });
        expect(res.status).toBe(404);
        await expect(res.json()).resolves.toEqual({ error: 'There is no transcript for this ticker yet' });
    });
    it('503 de origen: no disponible, nunca el mensaje del 404', async () => {
        stubFetch({ status: 503 });
        const { GET } = await loadRoute('https://backend.test');
        const es = await GET(req('ASTS'), { params: Promise.resolve({ ticker: 'ASTS' }) });
        await expect(es.json()).resolves.toEqual({ error: 'PDF no disponible' });
        const en = await GET(req('ASTS', 'gerarai_locale=en'), { params: Promise.resolve({ ticker: 'ASTS' }) });
        await expect(en.json()).resolves.toEqual({ error: 'PDF unavailable' });
    });
    it('ticker invalido: 400 con el copy inyectado, por idioma', async () => {
        const { GET } = await loadRoute('https://backend.test');
        const es = await GET(req('***'), { params: Promise.resolve({ ticker: '***' }) });
        expect(es.status).toBe(400);
        await expect(es.json()).resolves.toEqual({ error: 'Ticker no valido' });
        const en = await GET(req('***', 'gerarai_locale=en'), { params: Promise.resolve({ ticker: '***' }) });
        await expect(en.json()).resolves.toEqual({ error: 'Invalid ticker' });
    });
    it('backend no configurado: 503 con su mensaje, por idioma', async () => {
        const { GET } = await loadRoute(undefined);
        const es = await GET(req('ASTS'), { params: Promise.resolve({ ticker: 'ASTS' }) });
        expect(es.status).toBe(503);
        await expect(es.json()).resolves.toEqual({ error: 'Backend no configurado' });
        const en = await GET(req('ASTS', 'gerarai_locale=en'), { params: Promise.resolve({ ticker: 'ASTS' }) });
        await expect(en.json()).resolves.toEqual({ error: 'Backend not configured' });
    });
    it('cruzado: ticker invalido Y backend caido -> gana la validacion (400, no 503)', async () => {
        const { GET } = await loadRoute(undefined);
        const res = await GET(req('***'), { params: Promise.resolve({ ticker: '***' }) });
        expect(res.status).toBe(400);
        await expect(res.json()).resolves.toEqual({ error: 'Ticker no valido' });
    });
    it('ok: el pie del PDF recibe el aviso del idioma de la cookie', async () => {
        stubFetch({
            status: 200,
            body: { ticker: 'ASTS', title: 't', period: '2026-Q3', source_url: null, published_at: null, turns: [] },
        });
        const { GET } = await loadRoute('https://backend.test');
        const es = await GET(req('ASTS'), { params: Promise.resolve({ ticker: 'ASTS' }) });
        expect(es.status).toBe(200);
        expect(buildPdf).toHaveBeenLastCalledWith(expect.anything(), {
            footerDisclaimer: 'GerarAI — documento informativo, no es asesoramiento financiero',
        });
        await GET(req('ASTS', 'gerarai_locale=en'), { params: Promise.resolve({ ticker: 'ASTS' }) });
        expect(buildPdf).toHaveBeenLastCalledWith(expect.anything(), {
            footerDisclaimer: 'GerarAI — informational document, not financial advice',
        });
    });
});
