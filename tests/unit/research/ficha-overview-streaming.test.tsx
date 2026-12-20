import { isValidElement, type ReactElement, type ReactNode } from 'react';
import { describe, expect, it, vi } from 'vitest';

const providers = vi.hoisted(() => ({ analyst: vi.fn(), dividends: vi.fn() }));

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
    getResearchLongTermModel: async () => null,
    getResearchMoatWorkspace: async () => null,
    getResearchPeersWorkspace: async () => null,
    getResearchRedFlags: async () => null,
    getResearchTtm: async () => null,
    getMoatQualityScore: async () => null,
}));
vi.mock('@/lib/actions/company-follow.actions', () => ({ getCompanyFollowState: async () => null }));
vi.mock('@/lib/actions/market-workspace.actions', () => ({ getCompanyMarketSnapshot: async () => null }));
vi.mock('@/lib/actions/thesis-scenarios.actions', () => ({
    getThesisWithScenarios: async () => ({ thesis: null }),
}));
vi.mock('@/lib/actions/share-capital.actions', () => ({ getShareCapital: async () => null }));
vi.mock('@/lib/actions/research-tools.actions', () => ({ getManagementCredibility: async () => null }));
vi.mock('@/lib/actions/insider.actions', () => ({ getOwnershipSignals: async () => null }));
vi.mock('@/lib/research/analyst-targets', () => ({ getAnalystConsensus: providers.analyst }));
vi.mock('@/lib/research/dividends', () => ({ getCompanyDividends: providers.dividends }));
vi.mock('@/lib/research/key-stats', () => ({ getKeyStats: async () => null }));

import ResearchCompanyPage from '@/app/(root)/research/[ticker]/page';

type Props = {
    children?: ReactNode;
    title?: string;
    id?: string;
    build?: () => Promise<ReactNode>;
    glancePromise?: Promise<{ analysts: unknown }>;
    dividends?: unknown;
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

describe('ficha Resumen: la decisión no depende de analistas ni dividendos', () => {
    it('entrega el resumen real aun con ambos proveedores pendientes y conserva sus datos al llegar', async () => {
        const consensus = { target_mean: 150 };
        const history = { ticker: 'NVDA', count: 0, records: [] };
        const analyst = hold<typeof consensus>();
        const dividends = hold<typeof history>();
        providers.analyst.mockReturnValue(analyst.promise);
        providers.dividends.mockReturnValue(dividends.promise);
        const page = await ResearchCompanyPage({ params: Promise.resolve({ ticker: 'NVDA' }), searchParams: Promise.resolve({}) });
        const section = findElement(page, el => el.type === 'section' && el.props.id === 'resumen');
        const boundary = findElement(section, el => typeof el.props.build === 'function');
        expect(boundary?.props.build).toBeDefined();

        let beforeProvider: ReactNode;
        const build = boundary!.props.build!().then(content => { beforeProvider = content; return content; });
        try {
            await new Promise<void>(resolve => setTimeout(resolve, 0));
            expect(beforeProvider).toBeDefined();
            expect(findElement(beforeProvider, el => el.props.title === 'Última tesis')).toBeDefined();
        } finally {
            analyst.release(consensus);
            dividends.release(history);
            await build;
        }
        const glance = findElement(beforeProvider, el => Boolean(el.props.glancePromise));
        expect((await glance?.props.glancePromise)?.analysts).toBe(consensus);
        const dividendBlock = findElement(beforeProvider, el => typeof el.props.build === 'function');
        const dividendContent = await dividendBlock?.props.build?.();
        expect(findElement(dividendContent, el => el.props.dividends === history)).toBeDefined();
        expect(providers.analyst).toHaveBeenCalledTimes(1);
        expect(providers.dividends).toHaveBeenCalledTimes(1);
    });
});
