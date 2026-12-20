import { isValidElement, type ReactElement, type ReactNode } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const providers = vi.hoisted(() => ({ facts: vi.fn(), metrics: vi.fn(), ttm: vi.fn() }));

vi.mock('server-only', () => ({}));
vi.mock('next/headers', () => ({
    headers: async () => new Headers(),
    cookies: async () => ({ get: () => ({ value: 'es' }) }),
}));
vi.mock('@/lib/actions/research.actions', () => ({
    getResearchCompanySnapshot: async () => ({
        company: { ticker: 'NVDA', name: 'NVIDIA', exchange: 'NASDAQ', currency: 'USD', company_type: 'research_candidate' },
        valuation_summary: { status: 'missing' },
        research_health: { missing: [] },
        recent_changes: [],
        latest_thesis: null,
    }),
    getResearchFinancialsWorkspace: async (ticker: string) => {
        const [facts, calculatedMetrics, ttm] = await Promise.all([providers.facts(ticker), providers.metrics(ticker), providers.ttm(ticker)]);
        return { facts, calculatedMetrics, ttm };
    },
    getResearchFinancialFacts: providers.facts,
    getResearchCalculatedMetrics: providers.metrics,
    getResearchTtm: providers.ttm,
    getResearchValuationWorkspace: async () => null,
    getResearchLongTermModel: async () => null,
    getResearchDebtLeases: async () => null,
    getResearchValuationHistory: async () => null,
    getResearchShareholderIrr: async () => null,
    getResearchThesis5y: async () => null,
    getResearchNonRecurring: async () => null,
    getResearchMarginTrend: async () => null,
}));
vi.mock('@/lib/actions/company-follow.actions', () => ({ getCompanyFollowState: async () => null }));
vi.mock('@/lib/actions/market-workspace.actions', () => ({ getCompanyMarketSnapshot: async () => null }));
vi.mock('@/lib/actions/share-capital.actions', () => ({ getShareCapital: async () => null }));
vi.mock('@/lib/actions/research-tools.actions', () => ({ getDriverAssumptions: async () => null, getFinancialTerminal: async () => null }));
vi.mock('@/lib/research/dividends', () => ({ getCompanyDividends: async () => null }));
vi.mock('@/lib/research/key-stats', () => ({ getKeyStats: async () => null }));

import ResearchCompanyPage from '@/app/(root)/research/[ticker]/page';

type Props = {
    children?: ReactNode;
    title?: string;
    id?: string;
    build?: () => Promise<ReactNode>;
    ttm?: unknown;
    ttmPromise?: Promise<unknown>;
    facts?: unknown;
};

function findElement(node: ReactNode, matches: (node: ReactElement<Props>) => boolean): ReactElement<Props> | undefined {
    if (Array.isArray(node)) {
        for (const child of node) {
            const found = findElement(child, matches);
            if (found) return found;
        }
    } else if (isValidElement<Props>(node)) {
        if (matches(node)) return node;
        return findElement(node.props.children, matches);
    }
    return undefined;
}

function hold<T>() {
    let release!: (value: T) => void;
    const promise = new Promise<T>(resolve => { release = resolve; });
    return { promise, release };
}

describe('ficha Finanzas: TTM y deuda no esperan a los hechos oficiales', () => {
    beforeEach(() => { vi.clearAllMocks(); });
    it('mantiene hechos y métricas cuando TTM falla y no pinta un TTM inventado', async () => {
        const official = [{ id: 8, metric: 'revenue', value: 90 }];
        const calculated = [{ metric: 'roic', value: 0.1 }];
        providers.facts.mockResolvedValue(official);
        providers.metrics.mockResolvedValue(calculated);
        providers.ttm.mockRejectedValue(new Error('TTM sin servicio'));
        const page = await ResearchCompanyPage({ params: Promise.resolve({ ticker: 'NVDA' }), searchParams: Promise.resolve({ view: 'valoracion' }) });
        const section = findElement(page, el => el.type === 'section' && el.props.id === 'financieros');
        const boundary = findElement(section, el => typeof el.props.build === 'function');
        const panels = await boundary?.props.build?.();

        const ttmPanel = findElement(panels, el => /TTM/.test(el.props.title ?? ''));
        const ttmRead = findElement(ttmPanel, el => typeof el.props.build === 'function')?.props.build;
        expect(ttmRead).toBeDefined();
        await expect(ttmRead?.()).rejects.toThrow('TTM sin servicio');
        const factsPanel = findElement(panels, el => /Hechos financieros/.test(el.props.title ?? ''));
        const factsRead = await findElement(factsPanel, el => typeof el.props.build === 'function')?.props.build?.();
        expect(findElement(factsRead, el => el.props.facts === official)).toBeDefined();
        const dividends = findElement(panels, el => Boolean(el.props.ttmPromise));
        expect(await dividends?.props.ttmPromise).toBeNull();
    });

    it('entrega los paneles con los hechos pendientes y conserva los resultados y el TTM compartido', async () => {
        const canonical = { metrics: [] };
        const official = [{ id: 8, metric: 'revenue', value: 90 }];
        const facts = hold<typeof official>();
        providers.facts.mockReturnValue(facts.promise);
        providers.metrics.mockResolvedValue([]);
        providers.ttm.mockResolvedValue(canonical);
        const page = await ResearchCompanyPage({ params: Promise.resolve({ ticker: 'NVDA' }), searchParams: Promise.resolve({ view: 'valoracion' }) });
        const section = findElement(page, el => el.type === 'section' && el.props.id === 'financieros');
        const boundary = findElement(section, el => typeof el.props.build === 'function');
        expect(boundary?.props.build).toBeDefined();

        let beforeOfficial: ReactNode;
        const build = boundary!.props.build!().then(content => { beforeOfficial = content; return content; });
        try {
            await new Promise<void>(resolve => setTimeout(resolve, 0));
            const ttmPanel = findElement(beforeOfficial, el => /TTM/.test(el.props.title ?? ''));
            const ttmBody = await findElement(ttmPanel, el => typeof el.props.build === 'function')?.props.build?.();
            expect(findElement(ttmBody, el => el.props.ttm === canonical)).toBeDefined();
            const dividends = findElement(beforeOfficial, el => Boolean(el.props.ttmPromise));
            expect(dividends).toBeDefined();
            const renderDividends = dividends!.type as (props: Props) => Promise<ReactNode>;
            const dividendBody = await renderDividends(dividends!.props);
            expect(await findElement(dividendBody, el => Boolean(el.props.ttmPromise))?.props.ttmPromise).toBe(canonical);
            expect(providers.ttm).toHaveBeenCalledTimes(1);
        } finally {
            facts.release(official);
            await build;
        }
        const factPanel = findElement(beforeOfficial, el => /Hechos financieros/.test(el.props.title ?? ''));
        const factBody = await findElement(factPanel, el => typeof el.props.build === 'function')?.props.build?.();
        expect(findElement(factBody, el => el.props.facts === official)).toBeDefined();
        expect(providers.facts).toHaveBeenCalledTimes(1);
        expect(providers.metrics).toHaveBeenCalledTimes(1);
        expect(providers.ttm).toHaveBeenCalledTimes(1);
    });
});
