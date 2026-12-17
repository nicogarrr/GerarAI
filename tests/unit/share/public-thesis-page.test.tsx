import { prerender } from 'react-dom/static';
import { beforeEach, describe, expect, it, vi } from 'vitest';

// Página pública /t/[token] (#6282): 404 cuando el token no es publicable,
// noindex siempre (contenido compartido por token, no indexable), y solo los
// datos de la tesis publicada, sin cifras inventadas.
const mocks = vi.hoisted(() => ({ getPublicThesis: vi.fn() }));
vi.mock('next/headers', () => ({
    headers: async () => new Headers({ 'x-forwarded-for': '198.51.100.1, 203.0.113.7' }),
    cookies: async () => ({ get: () => undefined }),
}));
vi.mock('@/lib/i18n/client', () => ({ useT: () => (key: string) => key }));
vi.mock('next/navigation', () => ({
    notFound: () => { throw new Error('NOT_FOUND'); },
}));
vi.mock('@/lib/research/public-thesis', () => ({ getPublicThesis: mocks.getPublicThesis }));
vi.mock('@/lib/i18n/server', () => ({
    getT: async () => (key: string, params?: Record<string, unknown>) => (params ? `${key}:${JSON.stringify(params)}` : key),
    getFormat: async () => ({
        formatUserDate: (d: string) => d,
        formatMoney: (n: number | null) => String(n),
        formatPercent: (n: number | null) => String(n),
        // La página la usa desde #9204; sin ella el render válido rompía antes
        // de llegar a las aserciones (rojo preexistente del mock, no de la app).
        marginOfSafety: (m: number | null, b: number | null) => `mos(${m},${b})`,
        na: 'N/D',
    }),
    getLocale: async () => 'es',
}));
vi.mock('@/components/research/ThesisMarkdown', () => ({
    default: ({ content }: { content: string }) => <div data-testid="markdown-stub">{content}</div>,
}));

import PublicThesisPage, { generateMetadata } from '@/app/(public)/t/[token]/page';

const thesis = {
    company: { name: 'AST SpaceMobile', ticker: 'ASTS', currency: 'USD' },
    version: 3,
    published_at: '2026-11-01',
    rating: 'buy',
    current_price: 55.1,
    bear_value: null,
    base_value: null,
    bull_value: null,
    expected_value: 80,
    margin_of_safety: 0.31,
    executive_summary: 'Resumen ejecutivo de la tesis.',
    hypothesis: 'Hipótesis de la tesis.',
    catalysts: [{ label: 'Lanzamiento satélites', date: '2027-03-15' }],
    invalidation_criteria: ['Retraso regulatorio'],
    thesis_markdown: '## Análisis\nContenido.',
    data_confidence_score: 0.8,
    source_coverage_score: 0.7,
};

const params = (token: string) => Promise.resolve({ token });

beforeEach(() => {
    mocks.getPublicThesis.mockReset().mockResolvedValue(thesis);
});

describe('/t/[token]', () => {
    it('con tesis publicable: pinta empresa, ticker, aviso y CTA a la ficha', async () => {
        const page = await PublicThesisPage({ params: params('gts_abc') });
        const { prelude } = await prerender(page);
        const markup = await new Response(prelude).text();
        expect(markup).toContain('AST SpaceMobile');
        expect(markup).toContain('ASTS');
        expect(markup).toContain('researchShared.publicThesis.badge');
        expect(markup).toContain('researchShared.publicThesis.disclaimer');
        expect(markup).toContain('/research/ASTS');
        expect(markup).toContain('markdown-stub');
        expect(markup).toContain('Lanzamiento satélites');
        expect(markup).toContain('Retraso regulatorio');
    });

    it('sin tesis (token revocado o inválido): notFound, sin contenido', async () => {
        mocks.getPublicThesis.mockResolvedValue(null);
        await expect(PublicThesisPage({ params: params('gts_gone') })).rejects.toThrow('NOT_FOUND');
    });

    it.each(['limited', 'offline'])('%s admite reintento sin mostrar la tesis ni su token', async (state) => {
        mocks.getPublicThesis.mockResolvedValue(state === 'limited' ? { kind: 'limited', retryAfterSeconds: null } : state);
        const page = await PublicThesisPage({ params: params('gts_local') });
        const { prelude } = await prerender(page);
        const html = await new Response(prelude).text();
        expect(mocks.getPublicThesis).toHaveBeenCalledWith('gts_local', '203.0.113.7');
        expect(html).toContain('common.actions.retry');
        expect(html).toContain(state === 'limited' ? 'errors.friendly.rateLimit' : 'errors.friendly.offline');
        expect(html).not.toMatch(/gts_local|ASTS/);
        const meta = await generateMetadata({ params: params('gts_local') });
        expect(meta.referrer).toBe('no-referrer');
        expect(meta.robots).toEqual({ index: false, follow: false });
    });

    it('incorpora el Retry-After de la tesis al aviso inicial y no imprime el token', async () => {
        mocks.getPublicThesis.mockResolvedValue({ kind: 'limited', retryAfterSeconds: 30 });
        const page = await PublicThesisPage({ params: params('gts_local') });
        const { prelude } = await prerender(page);
        const html = await new Response(prelude).text();
        expect(html).toContain('errors.friendly.rateLimitWait');
        expect(html).toContain('disabled');
        expect(html).not.toContain('gts_local');
    });

    it('metadata: noindex siempre, con y sin tesis', async () => {
        const withThesis = await generateMetadata({ params: params('gts_abc') });
        expect(withThesis.robots).toEqual({ index: false, follow: false });
        expect(withThesis.referrer).toBe('no-referrer');
        expect(String(withThesis.title)).toContain('ASTS');

        mocks.getPublicThesis.mockResolvedValue(null);
        const without = await generateMetadata({ params: params('gts_gone') });
        expect(without.robots).toEqual({ index: false, follow: false });
        expect(without.referrer).toBe('no-referrer');
        expect(String(without.title)).toContain('researchShared.publicThesis.unavailableTitle');
    });
});
