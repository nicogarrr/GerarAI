import { isValidElement, type ReactElement, type ReactNode } from 'react';
import { describe, expect, it, vi } from 'vitest';

const providers = vi.hoisted(() => ({ library: vi.fn(), doctrine: vi.fn() }));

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
    getResearchDocumentsWorkspace: async () => ({ documents: [{
        id: 33, title: 'SEC 10-K', source_type: 'SEC', source_tier: 'primary', source_url: 'https://www.sec.gov/Archives/fixture',
        published_at: '2026-03-04',
    }], documentsTotal: 1, page: 1, pageInfo: null }),
    getResearchSourceAuditsWorkspace: async () => [],
    getResearchChangesWorkspace: async () => null,
    getResearchNews: async () => [],
    getResearchDebtLeases: async () => null,
    getResearchDataDepth: async () => null,
    getResearchClaimFreshness: async () => null,
    importResearchDocumentFile: vi.fn(),
    importResearchDocumentUrl: vi.fn(),
    importResearchSource: vi.fn(),
}));
vi.mock('@/lib/actions/company-follow.actions', () => ({ getCompanyFollowState: async () => null }));
vi.mock('@/lib/actions/market-workspace.actions', () => ({ getCompanyMarketSnapshot: async () => null }));
vi.mock('@/lib/actions/research-tools.actions', () => ({
    getManagementCredibility: async () => null,
    getDecisionLessons: async () => null,
    getKnowledgeDocumentsForTicker: providers.library,
    getKnowledgePrinciplesForTicker: providers.doctrine,
}));
vi.mock('@/lib/actions/investors.actions', () => ({ getCompanyHolders: async () => null }));
vi.mock('@/lib/actions/insider.actions', () => ({ getInsiderSummary: async () => null }));
vi.mock('@/lib/actions/politicians.actions', () => ({ getPoliticianTickerTrades: async () => null }));

import ResearchCompanyPage from '@/app/(root)/research/[ticker]/page';

type Props = {
    children?: ReactNode;
    title?: string;
    id?: string;
    href?: string;
    build?: () => Promise<ReactNode>;
    documents?: { id: number; title: string; url: string }[];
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

describe('ficha Fuentes: el archivo no depende de la biblioteca personal', () => {
    it('entrega el enlace original del filing antes de la biblioteca y conserva el título de la fuente de doctrina', async () => {
        const personal = [{ id: 7, title: 'Mi documento', author: null }];
        const principle = [{ id: 1, knowledge_document_id: 7, category: 'valuation', principle: 'Regla de prueba' }];
        const library = hold<typeof personal>();
        const doctrine = hold<typeof principle>();
        providers.library.mockReturnValue(library.promise);
        providers.doctrine.mockReturnValue(doctrine.promise);
        const page = await ResearchCompanyPage({ params: Promise.resolve({ ticker: 'NVDA' }), searchParams: Promise.resolve({ view: 'fuentes' }) });
        const section = findElement(page, el => el.type === 'section' && el.props.id === 'documentos');
        const boundary = findElement(section, el => typeof el.props.build === 'function');
        expect(boundary?.props.build).toBeDefined();

        let beforeProvider: ReactNode;
        const build = boundary!.props.build!().then(content => { beforeProvider = content; return content; });
        try {
            await new Promise<void>(resolve => setTimeout(resolve, 0));
            const archive = findElement(beforeProvider, el => Boolean(el.props.documents));
            expect(archive?.props.documents?.[0]).toMatchObject({
                id: 33, title: 'SEC 10-K', url: 'https://www.sec.gov/Archives/fixture',
            });
        } finally {
            library.release(personal);
            doctrine.release(principle);
            await build;
        }
        const panel = findElement(beforeProvider, el => el.props.title?.includes('doctrina') === true);
        const doctrineBuild = findElement(panel, el => typeof el.props.build === 'function');
        const doctrineBody = await doctrineBuild?.props.build?.();
        expect(findElement(doctrineBody, el => el.props.href?.includes('7') === true)?.props.children).toBe('Mi documento');
        expect(providers.library).toHaveBeenCalledTimes(1);
        expect(providers.doctrine).toHaveBeenCalledTimes(1);
    });
});
