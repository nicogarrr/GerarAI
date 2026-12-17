import { render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import ThesisReadingPage from '@/app/(root)/research/[ticker]/tesis/page';
import { SourceAuditDetail } from '@/components/research/SourceAuditDetail';
import { researchRequest } from '@/lib/research/client';
import { getResearchThesisWorkspace } from '@/lib/actions/research.actions';
import { legacyResearchRedirect } from '@/lib/research/research-views';
import { AppError } from '@/lib/types/errors';

vi.mock('next/navigation', () => ({ redirect: (href: string) => { throw new Error(`redirect:${href}`); } }));
vi.mock('next/headers', () => ({ cookies: async () => ({ get: () => undefined }), headers: async () => new Headers() }));
vi.mock('@/lib/actions/research.actions', () => ({ getResearchCompanySnapshot: vi.fn(), getResearchThesisWorkspace: vi.fn() }));
vi.mock('@/lib/research/client', () => ({ researchRequest: vi.fn() }));
vi.mock('@/lib/public-fonts-editorial', () => ({ publicEditorial: { variable: '' } }));

const archived = {
    id: 711, version: 11, status: 'published', shared: false, created_at: '2026-03-04T00:00:00Z',
    thesis_markdown: '# Tesis de DEMO — v11\n\n## Capítulo histórico\n\nSolo en la versión once.',
};
const pin = { versionId: '711', version: '11' };
const page = (query: Record<string, string | string[] | undefined> = pin) => ThesisReadingPage({
    params: Promise.resolve({ ticker: 'DEMO' }), searchParams: Promise.resolve(query),
});

beforeEach(() => {
    vi.stubEnv('NODE_ENV', 'production');
    vi.clearAllMocks();
    vi.mocked(researchRequest).mockResolvedValue([archived]);
});
afterEach(() => { vi.unstubAllEnvs(); });

describe('Fuentes → tesis publicada de la auditoría', () => {
    it('mantiene 54 destinos distintos y lee solo v11, aunque la última sea v14', async () => {
        const { unmount } = render(<>
            {Array.from({ length: 54 }, (_, n) => <SourceAuditDetail key={n} ticker="DEMO" audit={{
                id: n + 1, passed: true, source_coverage_score: 100, unsupported_claims: [], data_conflicts: [],
                weak_claims: [], required_fixes: [], thesis_version_id: 701 + n, thesis_version: 1 + n, thesis_published: true,
            }} />)}
        </>);
        const links = screen.getAllByRole('link');
        expect(new Set(links.map(a => a.getAttribute('href'))).size).toBe(54);
        const url = new URL(screen.getByRole('link', { name: 'Ver tesis v11' }).getAttribute('href')!, 'https://example.test');
        expect(url.pathname).toBe('/research/DEMO/tesis');
        expect(legacyResearchRedirect(url.pathname, url.search)).toBeNull();
        expect(Object.fromEntries(url.searchParams)).toEqual(pin);
        unmount();

        vi.mocked(getResearchThesisWorkspace).mockResolvedValue({ thesis: { id: 714, version: 14, status: 'final' } } as never);
        render(await page(Object.fromEntries(url.searchParams)));
        expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent(/DEMO.*v11/);
        expect(screen.getByText('Solo en la versión once.')).toBeInTheDocument();
        expect(screen.queryByText('Tesis de DEMO — v11')).toBeNull();
        expect(screen.getByRole('link', { name: /Fuentes/ })).toHaveAttribute('href', '/research/DEMO?view=fuentes#fuentes');
        expect(screen.queryByText(/v14|PDF|Markdown/)).toBeNull();
        expect(screen.getAllByRole('link')).toHaveLength(1);
        expect(screen.queryByRole('button')).toBeNull();
        expect(getResearchThesisWorkspace).not.toHaveBeenCalled();
        expect(researchRequest).toHaveBeenCalledTimes(1);
        expect(researchRequest).toHaveBeenCalledWith(
            '/api/thesis/DEMO/versions?published_version_id=711&page_size=1',
            expect.objectContaining({ cache: 'no-store' }),
        );
    });

    it.each([
        { version: '11' }, { versionId: '711' }, { ...pin, versionId: ['711', '712'] },
        { ...pin, version: ['11', '14'] }, { ...pin, version: '0' }, { ...pin, versionId: '1.2' },
        { ...pin, versionId: '2147483648' }, { ...pin, version: 'abc' }, { ...pin, expertRun: '1' },
    ])('no redirige ni consulta si la selección es ambigua: %j', async (query) => {
        render(await page(query));
        expect(screen.getByRole('status')).toHaveTextContent(/no está disponible/i);
        expect(researchRequest).not.toHaveBeenCalled();
    });

    it.each([
        [], [{ ...archived, id: 914 }], [{ ...archived, version: 14 }], [archived, { ...archived, id: 714 }],
        [{ ...archived, status: 'final' }], [{ ...archived, status: 'draft' }], [{ ...archived, shared: true }],
        [{ ...archived, status: 'superseded' }], [{ ...archived, stale: true }], [{ ...archived, status: 'expired' }],
        [{ ...archived, shared: undefined }], [{ ...archived, margin_of_safety_status: 'withheld' }],
        [{ ...archived, valuation_withheld_reason: 'blocked' }], [{ ...archived, thesis_markdown: ' ' }],
    ].map(rows => ({ rows })))('no sustituye la versión ni muestra contenido retenido: %#', async ({ rows }) => {
        vi.mocked(researchRequest).mockResolvedValue(rows);
        render(await page());
        expect(screen.getByRole('status')).toHaveTextContent(/no está disponible/i);
        expect(screen.queryByText('Solo en la versión once.')).toBeNull();
        expect(getResearchThesisWorkspace).not.toHaveBeenCalled();
    });

    it.each([401, 403, 404])('da el mismo estado neutro para HTTP %i', async (status) => {
        vi.mocked(researchRequest).mockRejectedValue(new AppError('private detail', 'RESEARCH_API_ERROR', status));
        render(await page());
        expect(screen.getByRole('status')).toHaveTextContent(/no está disponible/i);
        expect(screen.queryByText(/private detail/)).toBeNull();
    });

    it('reintenta la misma versión si falla la lectura', async () => {
        vi.mocked(researchRequest).mockRejectedValue(new Error('timeout'));
        render(await page());
        expect(screen.getByRole('alert')).toHaveTextContent(/No se pudo cargar/);
        expect(screen.getByRole('link', { name: 'Reintentar' })).toHaveAttribute('href', '/research/DEMO/tesis?versionId=711&version=11');
    });
});
