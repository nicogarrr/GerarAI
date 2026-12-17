import { prerender } from 'react-dom/static';
import { beforeEach, describe, expect, it, vi } from 'vitest';

// Prerender de app/(root)/research/page.tsx: el tono de la variación de las
// tarjetas sigue la regla redondeada compartida (changeToneClass).
const mocks = vi.hoisted(() => ({
    dashboard: vi.fn(),
    snapshots: vi.fn(),
    positions: vi.fn(),
    watchlist: vi.fn(),
    dated: vi.fn(),
    extended: vi.fn(),
    snapshotsLean: vi.fn(),
}));
vi.mock('next/headers', () => ({ cookies: async () => ({ get: () => undefined }), headers: async () => new Headers() }));
vi.mock('@/lib/actions/research.actions', () => ({
    getResearchDashboard: mocks.dashboard,
    getResearchCompanySnapshots: mocks.snapshots,
    getResearchCompanySnapshotsLean: mocks.snapshotsLean,
    getResearchPortfolioPositions: mocks.positions,
}));
vi.mock('@/lib/actions/watchlist.actions', () => ({ getWatchlistState: mocks.watchlist, getExtendedQuotes: mocks.extended }));
vi.mock('@/lib/market/dated-change', () => ({ fetchDatedChanges: mocks.dated }));

import ResearchPage from '@/app/(root)/research/page';

const company = (ticker: string) => ({
    ticker, name: `${ticker} Inc`, sector: 'Tecnología', industry: 'Software', is_target: false, metrics: {},
});

const dated = (changePercent: number) => ({
    price: 10, currency: 'USD', change: 0, changePercent, previousClose: 10, date: '2026-11-28',
});

beforeEach(() => {
    for (const key of ['dashboard', 'snapshots', 'positions', 'watchlist', 'dated', 'extended', 'snapshotsLean'] as const) mocks[key].mockReset();
    mocks.extended.mockResolvedValue({});
    mocks.snapshotsLean.mockResolvedValue({ snapshots: {}, missing: [] });
    mocks.positions.mockResolvedValue([]);
    mocks.watchlist.mockResolvedValue({ items: [], unavailable: false });
    mocks.snapshots.mockResolvedValue({ snapshots: {}, missing: [] });
});

describe('/research: tono de la variación en las tarjetas', () => {
    it('lo que se ve «0,00 %» va neutro; desde 0,01 % lleva tono; sin cierre, N/D neutro', async () => {
        mocks.dashboard.mockResolvedValue({
            companies: [company('PLANO'), company('SUBE'), company('BAJA'), company('NADA')],
            thesisTickers: [],
        });
        mocks.dated.mockResolvedValue({
            PLANO: dated(0.004),
            SUBE: dated(0.005),
            BAJA: dated(-0.005),
        });
        const page = await ResearchPage({ searchParams: Promise.resolve({ scope: 'all' }) });
        const { prelude } = await prerender(page);
        const html = await new Response(prelude).text();
        // El espacio antes de % es NBSP en es-ES: \s* lo cubre.
        expect(html).toMatch(/font-mono[^"]*text-gray-500">0,00\s*%/);
        expect(html).toMatch(/font-mono[^"]*text-good">\+0,01\s*%/);
        expect(html).toMatch(/font-mono[^"]*text-bad">-0,01\s*%/);
        // Sin cierre datado no hay variación que tonar: precio no disponible
        // con su motivo, en neutro.
        expect(html).toContain('Precio N/D');
        expect(html).toContain('Sin cierre registrado');
    });
});
