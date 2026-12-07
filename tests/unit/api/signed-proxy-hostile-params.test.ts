/**
 * Barrido uniforme de segmentos hostiles en los proxies firmados.
 *
 * Cada route handler con segmento dinamico valida el valor ANTES de firmar:
 * un ticker con `..`, barras, espacios o control nunca debe llegar al fetch
 * firmado (la firma cubre el path normalizado, asi que un segmento que se
 * normaliza fuera cambiaria de endpoint con firma valida). Este barrido fija
 * para TODOS los proxies: segmento hostil -> 400 y cero llamadas upstream.
 */
import { NextRequest } from 'next/server';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const { identity, user, researchRequest, buildMemoPdf, buildTranscriptPdf, fetchSiteIcon } =
    vi.hoisted(() => ({
        identity: vi.fn(),
        user: vi.fn(),
        researchRequest: vi.fn(),
        buildMemoPdf: vi.fn(),
        buildTranscriptPdf: vi.fn(),
        fetchSiteIcon: vi.fn(),
    }));

vi.mock('@/lib/auth/research-identity', () => ({ researchIdentityHeaders: identity }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: user }));
vi.mock('@/lib/research/client', () => ({ researchRequest }));
vi.mock('@/lib/thesis/memo-pdf', () => ({ buildMemoPdf }));
vi.mock('@/lib/transcripts/transcript-pdf', () => ({ buildTranscriptPdf }));
vi.mock('@/lib/logos/site-icon', () => ({
    fetchSiteIcon,
    domainFromWebsite: vi.fn().mockReturnValue(null),
}));

const HOSTILE_TICKERS = [
    '..',
    '..%2F..',
    'a/b',
    'a%2Fb',
    'A B',
    'A?B',
    'AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA',
    'M"',
    'M\nM',
    '',
];
const HOSTILE_IDS = ['0', '-1', '01', '1.5', '1e3', 'abc', '1 2', '99999999999999999999999999'];

function ctx<T extends Record<string, string>>(params: T) {
    return { params: Promise.resolve(params) };
}

type RouteHandler = (
    request: NextRequest,
    context: { params: Promise<Record<string, string>> },
) => unknown;

let fetchSpy: ReturnType<typeof vi.fn>;

beforeEach(() => {
    vi.resetModules();
    vi.clearAllMocks();
    vi.stubEnv('FMP_BACKEND_URL', 'https://backend.example');
    user.mockResolvedValue({ id: 'u1' });
    identity.mockResolvedValue({ 'x-research-user': 'u1' });
    fetchSpy = vi.fn();
    vi.stubGlobal('fetch', fetchSpy);
});

describe('segmentos de ticker hostiles: 400 sin llamada upstream', () => {
    const routes: Array<{
        name: string;
        load: () => Promise<RouteHandler>;
        url: string;
    }> = [
        { name: 'thesis/[ticker]/pdf', load: async () => (await import('@/app/api/thesis/[ticker]/pdf/route')).GET as never, url: 'http://localhost/api/thesis/x/pdf' },
        { name: 'thesis-memo/[ticker]', load: async () => (await import('@/app/api/thesis-memo/[ticker]/route')).GET as never, url: 'http://localhost/api/thesis-memo/x' },
        { name: 'transcripts/[ticker]/pdf', load: async () => (await import('@/app/api/transcripts/[ticker]/pdf/route')).GET as never, url: 'http://localhost/api/transcripts/x/pdf' },
        { name: 'logo/[ticker]', load: async () => (await import('@/app/api/logo/[ticker]/route')).GET as never, url: 'http://localhost/api/logo/x' },
        { name: 'companies/[ticker]/extended-quote', load: async () => (await import('@/app/api/companies/[ticker]/extended-quote/route')).GET as never, url: 'http://localhost/api/companies/x/extended-quote' },
        { name: 'companies/[ticker]/novedades', load: async () => (await import('@/app/api/companies/[ticker]/novedades/route')).GET as never, url: 'http://localhost/api/companies/x/novedades' },
        { name: 'companies/[ticker]/changes-since', load: async () => (await import('@/app/api/companies/[ticker]/changes-since/route')).GET as never, url: 'http://localhost/api/companies/x/changes-since?since=2026-01-01T00:00:00Z' },
        { name: 'thesis/[ticker]/audio', load: async () => (await import('@/app/api/thesis/[ticker]/audio/route')).GET as never, url: 'http://localhost/api/thesis/x/audio' },
        { name: 'thesis/[ticker]/audio (POST)', load: async () => (await import('@/app/api/thesis/[ticker]/audio/route')).POST as never, url: 'http://localhost/api/thesis/x/audio' },
        { name: 'thesis/[ticker]/audio/status', load: async () => (await import('@/app/api/thesis/[ticker]/audio/status/route')).GET as never, url: 'http://localhost/api/thesis/x/audio/status' },
    ];

    for (const route of routes) {
        it(`${route.name} rechaza todo ticker hostil sin tocar el backend`, async () => {
            const handler = await route.load();
            for (const ticker of HOSTILE_TICKERS) {
                const response = (await handler(
                    new NextRequest(route.url),
                    ctx({ ticker }),
                )) as Response;
                expect(response.status, `${route.name} acepto ${JSON.stringify(ticker)}`).toBe(400);
            }
            expect(fetchSpy).not.toHaveBeenCalled();
            expect(identity).not.toHaveBeenCalled();
            expect(researchRequest).not.toHaveBeenCalled();
        });
    }
});

describe('eventId hostil en los proxies de news: 400 sin llamada upstream', () => {
    const routes: Array<{
        name: string;
        load: () => Promise<RouteHandler>;
    }> = [
        { name: 'news/[eventId]/translation', load: async () => (await import('@/app/api/news/[eventId]/translation/route')).POST as never },
        { name: 'news/[eventId]/translation/summary', load: async () => (await import('@/app/api/news/[eventId]/translation/summary/route')).POST as never },
        { name: 'news/[eventId]/second-order', load: async () => (await import('@/app/api/news/[eventId]/second-order/route')).GET as never },
    ];

    for (const route of routes) {
        it(`${route.name} rechaza todo eventId hostil sin tocar el backend`, async () => {
            const handler = await route.load();
            for (const eventId of HOSTILE_IDS) {
                const response = (await handler(
                    new NextRequest('http://localhost/api/news/1/x'),
                    ctx({ eventId }),
                )) as Response;
                expect(response.status, `${route.name} acepto ${JSON.stringify(eventId)}`).toBe(400);
            }
            expect(fetchSpy).not.toHaveBeenCalled();
            expect(identity).not.toHaveBeenCalled();
            expect(researchRequest).not.toHaveBeenCalled();
        });
    }
});

describe('query hostil en proxies que la aceptan: 400 sin llamada upstream', () => {
    it('novedades rechaza days no numerico o fuera de 1-30', async () => {
        const { GET } = await import('@/app/api/companies/[ticker]/novedades/route');
        for (const days of ['abc', '0', '31', '1;DROP', '-5', '1.5']) {
            const response = await GET(
                new NextRequest(`http://localhost/api/companies/MSFT/novedades?days=${encodeURIComponent(days)}`),
                ctx({ ticker: 'MSFT' }),
            );
            expect(response.status, `days=${days}`).toBe(400);
        }
        expect(researchRequest).not.toHaveBeenCalled();
    });

    it('changes-since rechaza since que no es fecha ISO', async () => {
        const { GET } = await import('@/app/api/companies/[ticker]/changes-since/route');
        for (const since of ['ayer', '2026-13-99T00:00:00Z', '1;DROP', '../../etc/passwd']) {
            const response = await GET(
                new NextRequest(`http://localhost/api/companies/MSFT/changes-since?since=${encodeURIComponent(since)}`),
                ctx({ ticker: 'MSFT' }),
            );
            expect(response.status, `since=${since}`).toBe(400);
        }
        expect(researchRequest).not.toHaveBeenCalled();
    });

    it('audio ignora version que no es entero corto (no la reenvia)', async () => {
        fetchSpy.mockResolvedValue(new Response(new Uint8Array([1]), { status: 200 }));
        const { GET } = await import('@/app/api/thesis/[ticker]/audio/route');
        const response = await GET(
            new NextRequest('http://localhost/api/thesis/MSFT/audio?version=1;DROP'),
            ctx({ ticker: 'MSFT' }),
        );
        expect(response.status).toBe(200);
        const calledUrl = String(fetchSpy.mock.calls[0][0]);
        expect(calledUrl).not.toContain('version=');
    });
});
