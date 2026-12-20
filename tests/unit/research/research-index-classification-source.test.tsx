import { prerender } from 'react-dom/static';
import { beforeEach, describe, expect, it, vi } from 'vitest';

// Ejecuta app/(root)/research/page.tsx (prerender): la clasificación va por /snapshots/lean
// salvo sort=coverage, y los visibles se piden SIEMPRE completos. Lo que un regex del
// código fuente no ve: el cableado real de page.tsx.
const mocks = vi.hoisted(() => ({
    dashboard: vi.fn(),
    snapshots: vi.fn(),
    lean: vi.fn(),
    positions: vi.fn(),
    watchlist: vi.fn(),
    dated: vi.fn(),
}));
vi.mock('next/headers', () => ({ cookies: async () => ({ get: () => undefined }), headers: async () => new Headers() }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: async () => ({ id: 'u-test' }) }));
vi.mock('@/lib/actions/research.actions', () => ({
    getResearchDashboard: mocks.dashboard,
    getResearchCompanySnapshots: mocks.snapshots,
    getResearchCompanySnapshotsLean: mocks.lean,
    getResearchPortfolioPositions: mocks.positions,
}));
vi.mock('@/lib/actions/watchlist.actions', () => ({ getWatchlistState: mocks.watchlist, getExtendedQuotes: async () => ({}) }));
vi.mock('@/lib/market/dated-change', () => ({ fetchDatedChanges: mocks.dated }));

import ResearchPage from '@/app/(root)/research/page';

const company = (ticker: string) => ({
    ticker, name: `${ticker} Inc`, sector: 'Tecnología', industry: 'Software', is_target: false, metrics: {},
});

async function render(searchParams: Record<string, string>) {
    const page = await ResearchPage({ searchParams: Promise.resolve(searchParams) });
    const { prelude } = await prerender(page);
    return new Response(prelude).text();
}

beforeEach(() => {
    for (const key of Object.keys(mocks) as Array<keyof typeof mocks>) mocks[key].mockReset();
    mocks.positions.mockResolvedValue([]);
    mocks.watchlist.mockResolvedValue({ items: [], unavailable: false });
    mocks.dated.mockResolvedValue({});
    mocks.dashboard.mockResolvedValue({
        companies: [company('AAA'), company('BBB')],
        thesisTickers: ['AAA', 'BBB'],
    });
    mocks.snapshots.mockResolvedValue({ snapshots: {}, missing: [] });
});

describe('/research: clasificación lean y visibles completos', () => {
    it('sort=margin: clasifica por lean; el ticker que lean no devuelve (ni missing) se pide completo', async () => {
        mocks.lean.mockResolvedValue({ snapshots: { AAA: { latest_thesis: null, valuation_summary: null, model_summary: null } }, missing: [] });
        await render({ scope: 'all', sort: 'margin' });
        expect(mocks.lean).toHaveBeenCalledTimes(1);
        expect(mocks.lean.mock.calls[0][0].slice().sort()).toEqual(['AAA', 'BBB']);
        const fullTickers = mocks.snapshots.mock.calls.flatMap((call) => call[0] as string[]);
        // BBB faltó en la respuesta lean: se trata como no legible y se reintenta completo.
        expect(fullTickers).toContain('BBB');
        // Los visibles con tesis se piden completos aunque lean ya los trajera (falta research_health).
        expect(fullTickers).toContain('AAA');
    });

    it('sort=coverage: NO usa lean (necesita research_health)', async () => {
        await render({ scope: 'all', sort: 'coverage' });
        expect(mocks.lean).not.toHaveBeenCalled();
        expect(mocks.snapshots).toHaveBeenCalled();
    });

    it('lean caído: ambos tickers no legibles y se reintentan completos, sin romper la página', async () => {
        mocks.lean.mockRejectedValue(new Error('backend'));
        const html = await render({ scope: 'all', sort: 'margin' });
        expect(html).toContain('<main');
        const fullTickers = mocks.snapshots.mock.calls.flatMap((call) => call[0] as string[]);
        expect(fullTickers.slice().sort()).toEqual(['AAA', 'BBB']);
    });

    it('no muestra ni pagina un ranking que depende de una lista de tesis no disponible', async () => {
        mocks.dashboard.mockResolvedValue({
            companies: Array.from({ length: 90 }, (_, i) => company(`FIX${i}`)),
            thesisTickers: null,
        });
        const doc = new DOMParser().parseFromString(
            await render({ scope: 'all', sort: 'margin', page: '2', q: 'FIX' }), 'text/html',
        );
        expect(doc.body.textContent).toContain('No se pudo ordenar por este criterio');
        expect(doc.querySelector('a[href="/research?q=FIX&scope=all&sort=margin&page=2"]')?.textContent).toContain('Reintentar');
        expect(doc.querySelector('a[href="/research?q=FIX&scope=all"]')?.textContent).toContain('Relevancia');
        expect(doc.querySelector('a[href^="/research/FIX"]')).toBeNull();
        expect(doc.querySelector('nav[aria-label="Paginación de empresas"]')).toBeNull();
        expect(mocks.dated).not.toHaveBeenCalled();
    });

    it('no confunde falta de lista de tesis con cero resultados al buscar dentro de Valorables', async () => {
        mocks.dashboard.mockResolvedValue({ companies: [company('AAA')], thesisTickers: null });
        const html = await render({ scope: 'valuable', q: 'AAA' });
        expect(html).toContain('No se pudo calcular qué empresas son valorables');
        expect(html).not.toContain('sin coincidencias');
        expect(mocks.dated).not.toHaveBeenCalled();
    });

    it('la clasificación se cachea por usuario Y modo: lean cacheado no sirve al orden por cobertura', async () => {
        const lean = { latest_thesis: null, valuation_summary: null, model_summary: null };
        mocks.lean.mockResolvedValue({ snapshots: { AAA: lean, BBB: lean }, missing: [] });
        await render({ scope: 'all', sort: 'margin' });
        await render({ scope: 'all', sort: 'valuation' });
        expect(mocks.lean).toHaveBeenCalledTimes(1); // 2ª render: caché lean del mismo usuario
        const before = mocks.snapshots.mock.calls.length;
        await render({ scope: 'all', sort: 'coverage' });
        expect(mocks.lean).toHaveBeenCalledTimes(1);
        expect(mocks.snapshots.mock.calls.length).toBeGreaterThan(before); // modo full: no reutiliza la caché lean
    });
});

it('oculta el rating derivado de un margen rechazado sin ocultar recomendaciones independientes', async () => {
    const audited = (rating: string, margin: number, summaryMargin: number | null = null) => ({
        latest_thesis: {
            status: 'published', version: 1, created_at: '2026-12-01',
            rating, margin_of_safety: margin, margin_of_safety_status: 'verified',
        },
        model_summary: { status: 'ok', publishable: true },
        valuation_summary: {
            status: 'ok', margin_of_safety: summaryMargin, margin_of_safety_status: 'verified',
        },
        research_health: { score: 80 },
    });
    const snapshots = {
        CHTR: audited('attractive', 0.96),
        AMD: audited('expensive', -7.766),
        ALT: audited('expensive', -7.766, 0.25),
        OK: audited('attractive', 0.30),
        REC: audited('hold', 0.96),
    };
    mocks.dashboard.mockResolvedValue({
        companies: Object.keys(snapshots).map(company), thesisTickers: Object.keys(snapshots),
    });
    mocks.snapshots.mockResolvedValue({ snapshots, missing: [] });
    const doc = new DOMParser().parseFromString(await render({ scope: 'all' }), 'text/html');
    const card = (ticker: string) => doc.querySelector(`a[href="/research/${ticker}"]`)?.closest('li')?.textContent ?? '';
    expect(card('CHTR')).toContain('Margen no publicado');
    expect(card('CHTR')).not.toContain('atractiva');
    expect(card('AMD')).toContain('Margen no publicado');
    expect(card('AMD')).not.toContain('cara');
    expect(card('ALT')).toContain('+25,0');
    expect(card('ALT')).not.toContain('cara');
    expect(card('OK')).toContain('atractiva');
    expect(card('REC')).toContain('mantener');
});
