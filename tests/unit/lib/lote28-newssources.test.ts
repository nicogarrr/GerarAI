/**
 * Lote 28 de cobertura frontend: actions/newsSources (agregador con fallback
 * de Finnhub + Alpha Vantage + NewsAPI + Marketaux). Baselines medidos.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
    requireAuthenticatedUser: vi.fn(async () => ({ id: 'u1' })),
    getFinnhubNewsCandidates: vi.fn(async () => [] as unknown[]),
}));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: mocks.requireAuthenticatedUser }));
vi.mock('@/lib/news/finnhub-only-news', () => ({ getFinnhubNewsCandidates: mocks.getFinnhubNewsCandidates }));
// El filtro vive en su propio modulo (con su cobertura); aqui se pinea que el
// AGREGADOR lo aplica, no su logica interna.
vi.mock('@/lib/newsRelevance', () => ({
    isFinanciallyRelevant: (a: { headline?: string }) => !(a.headline ?? '').includes('SPORT'),
}));

import { getCompanyNewsWithFallback, getNewsWithFallback } from '@/lib/actions/newsSources.actions';
import { requestCache } from '@/lib/cache/requestCache';

const fetchMock = vi.fn();
const ENV_KEYS = ['ALPHA_VANTAGE_API_KEY', 'NEWSAPI_KEY', 'MARKETAUX_API_KEY'] as const;
const savedEnv: Record<string, string | undefined> = {};

function okJson(payload: unknown) {
    return new Response(JSON.stringify(payload), {
        status: 200, headers: { 'content-type': 'application/json' } });
}
function article(id: string, url: string, datetime: number, headline = `Noticia ${id}`) {
    return { id, url, datetime, headline, summary: 's', source: 'S', image: '', related: '', category: 'general' };
}

beforeEach(() => {
    vi.stubGlobal('fetch', fetchMock);
    requestCache.clear();
    fetchMock.mockReset();
    mocks.getFinnhubNewsCandidates.mockReset();
    mocks.getFinnhubNewsCandidates.mockResolvedValue([]);
    for (const k of ENV_KEYS) { savedEnv[k] = process.env[k]; delete process.env[k]; }
});
afterEach(() => {
    vi.unstubAllGlobals();
    for (const k of ENV_KEYS) {
        if (savedEnv[k] === undefined) delete process.env[k]; else process.env[k] = savedEnv[k];
    }
});

describe('newsSources.actions: fallback honesto entre proveedores', () => {
    it('sin claves de API y sin Finnhub -> [] y ningun fetch saliente', async () => {
        expect(await getNewsWithFallback(['SAN'])).toEqual([]);
        expect(fetchMock).not.toHaveBeenCalled();
        expect(mocks.requireAuthenticatedUser).toHaveBeenCalled();
    });
    it('respuesta no-ok o payload sin su array -> ese proveedor aporta 0 sin tumbar el agregado', async () => {
        process.env.ALPHA_VANTAGE_API_KEY = 'k';
        process.env.NEWSAPI_KEY = 'k';
        process.env.MARKETAUX_API_KEY = 'k';
        fetchMock.mockImplementation(async (url: string) => {
            if (url.includes('alphavantage')) return new Response(null, { status: 500 });
            if (url.includes('newsapi')) return okJson({ no_articles: true });
            if (url.includes('marketaux')) return okJson({ data: [
                { uuid: 'm1', title: 'Sube el Ibex', published_at: '2026-12-10T10:00:00Z', url: 'https://m.io/1' },
            ] });
            throw new Error('url inesperada');
        });
        const out = await getNewsWithFallback(undefined, 5);
        expect(out).toHaveLength(1);
        expect(out[0].id).toBe('marketaux-m1');
        // Sin medio en el payload, el agregador no se pinta como fuente.
        expect(out[0].source).toBe('');
        // Segunda ronda: cada proveedor pasa por su otro camino de fallo
        // (payload sin su array propio: feed / articles / data).
        requestCache.clear();
        fetchMock.mockImplementation(async (url: string) => {
            if (url.includes('alphavantage')) return okJson({ no_feed: true });
            if (url.includes('newsapi')) return new Response(null, { status: 503 });
            if (url.includes('marketaux')) return okJson({ items: [] });
            throw new Error('url inesperada');
        });
        expect(await getNewsWithFallback(undefined, 5)).toEqual([]);
        // Tercera ronda: Marketaux con no-ok.
        fetchMock.mockImplementation(async (url: string) => {
            if (url.includes('marketaux')) return new Response(null, { status: 502 });
            return okJson({});
        });
        expect(await getNewsWithFallback(undefined, 5)).toEqual([]);
    });
    it('articulo sin titular o sin URL no sale en portada', async () => {
        process.env.ALPHA_VANTAGE_API_KEY = 'k';
        fetchMock.mockResolvedValue(okJson({ feed: [
            { time_published: '20261210T100000', url: 'https://a.io/ok', title: 'Banca al alza', summary: 'x' },
            { time_published: '20261210T100000', url: '', title: 'Sin url' },
            { time_published: '20261210T100000', url: 'https://a.io/no-title', title: '' },
        ] }));
        const out = await getNewsWithFallback(undefined, 5);
        expect(out).toHaveLength(1);
        expect(out[0].url).toBe('https://a.io/ok');
        expect(out[0].id).toMatch(/^av-/);
    });
    it('agrega de todos, deduplica por URL normalizada, filtra relevancia, ordena por fecha y corta a maxArticles', async () => {
        process.env.NEWSAPI_KEY = 'k';
        process.env.MARKETAUX_API_KEY = 'k';
        const old_ = '2026-12-01T10:00:00Z';
        const mid = '2026-12-05T10:00:00Z';
        const new_ = '2026-12-10T10:00:00Z';
        mocks.getFinnhubNewsCandidates.mockResolvedValue([
            article('f-dup', 'https://X.io/dup/', 4, 'Banca central sube tipos'),
            article('f-old', 'https://f.io/old', 1),
        ]);
        fetchMock.mockImplementation(async (url: string) => {
            if (url.includes('newsapi')) return okJson({ articles: [
                { publishedAt: mid, url: ' https://x.io/dup/ ', title: 'DUPLICADA de la de Finnhub (misma URL, otro caso)', description: 'd', source: { name: 'N' } },
                { publishedAt: new_, url: 'https://n.io/sport', title: 'SPORT: gana el derbi', description: 'd' },
            ] });
            if (url.includes('marketaux')) return okJson({ data: [
                { uuid: 'm-new', title: 'Nueva', published_at: new_, url: 'https://m.io/new' },
                { uuid: 'm-mid', title: 'Media', published_at: mid, url: 'https://m.io/mid' },
            ] });
            throw new Error('url inesperada');
        });
        const out = await getNewsWithFallback(undefined, 3);
        // Deduplicada (representante = copia más reciente, la de NewsAPI),
        // SPORT filtrada, orden cronológico desc, corte a 3.
        expect(out.map((a) => a.url.trim())).toEqual(['https://m.io/new', 'https://x.io/dup/', 'https://m.io/mid']);
        expect(out.some((a) => a.headline.includes('SPORT'))).toBe(false);
        // La consulta por simbolos viaja a los proveedores fetch.
        fetchMock.mockClear();
        await getNewsWithFallback(['SAN', 'BBVA'], 2);
        const urls = fetchMock.mock.calls.map((c) => c[0] as string);
        expect(urls.find((u) => u.includes('newsapi'))).toContain('SAN');
        expect(urls.find((u) => u.includes('marketaux'))).toContain('symbols=SAN,BBVA');
    });
    it('un proveedor que revienta no tumba a los demas (fallback real)', async () => {
        process.env.ALPHA_VANTAGE_API_KEY = 'k';
        process.env.NEWSAPI_KEY = 'k';
        process.env.MARKETAUX_API_KEY = 'k';
        const errSpy = vi.spyOn(console, 'error').mockImplementation(() => {});
        fetchMock.mockRejectedValue(new Error('red caida'));
        mocks.getFinnhubNewsCandidates.mockResolvedValue([article('f1', 'https://f.io/1', 9)]);
        const out = await getNewsWithFallback(undefined, 6);
        expect(out).toHaveLength(1);
        expect(out[0].id).toBe('f1');
        // Los tres proveedores fetch registraron su error y devolvieron [].
        expect(errSpy).toHaveBeenCalledTimes(3);
        errSpy.mockRestore();
    });
    it('un articulo del agregado sin URL se descarta antes de deduplicar', async () => {
        mocks.getFinnhubNewsCandidates.mockResolvedValue([
            article('sin-url', '', 9),
            article('con-url', 'https://f.io/ok', 8),
        ]);
        const out = await getNewsWithFallback(undefined, 6);
        expect(out.map((a) => a.id)).toEqual(['con-url']);
    });
    it('consulta 60 candidatas de Marketaux por empresa y devuelve solo las 20 más recientes', async () => {
        process.env.MARKETAUX_API_KEY = 'k';
        // Titulares únicos y en orden ascendente para que el corte se mida
        // tras ordenar/seleccionar, no por duplicados ni por tamaño del mock.
        const candidates = Array.from({ length: 25 }, (_, i) => ({
            uuid: `c-${i}`,
            title: `SAN segmento${String.fromCharCode(97 + i)}`,
            published_at: new Date(Date.UTC(2026, 11, 10, i)).toISOString(),
            url: `https://marketaux.example/story/${i}`,
        }));
        fetchMock.mockResolvedValue(okJson({ data: candidates }));
        const out = await getCompanyNewsWithFallback('san');
        expect(fetchMock).toHaveBeenCalledTimes(1);
        const query = new URL(fetchMock.mock.calls[0][0] as string).searchParams;
        expect(query.get('symbols')).toBe('san');
        expect(query.get('limit')).toBe('60');
        expect(out.map((item) => item.id)).toEqual(candidates.slice(-20).reverse().map((item) => `marketaux-${item.uuid}`));
        expect(out.every((item) => item.related === 'SAN')).toBe(true);
        expect(mocks.requireAuthenticatedUser).toHaveBeenCalled();
    });
});
