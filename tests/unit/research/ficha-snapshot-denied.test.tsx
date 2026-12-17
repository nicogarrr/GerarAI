import { render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

const fixture = vi.hoisted(() => ({ locale: 'es' as 'es' | 'en', snapshot: vi.fn() }));
vi.mock('server-only', () => ({}));
vi.mock('next/headers', () => ({
    headers: async () => new Headers(),
    cookies: async () => ({ get: () => ({ value: fixture.locale }) }),
}));
vi.mock('@/lib/actions/research.actions', () => ({ getResearchCompanySnapshot: fixture.snapshot, getResearchLongTermModel: async () => null, getMoatQualityScore: async () => null }));
vi.mock('@/lib/actions/company-follow.actions', () => ({ getCompanyFollowState: async () => null }));
vi.mock('@/lib/actions/market-workspace.actions', () => ({ getCompanyMarketSnapshot: async () => null }));
vi.mock('@/lib/actions/thesis-scenarios.actions', () => ({ getThesisWithScenarios: async () => null }));

import ResearchCompanyPage from '@/app/(root)/research/[ticker]/page';
import { AppError } from '@/lib/types/errors';
import BackendOffline from '@/components/system/BackendOffline';

const props = () => ({ params: Promise.resolve({ ticker: 'MSFT' }), searchParams: Promise.resolve({}) });

describe('/research/[ticker]: denegación del snapshot', () => {
    it.each([
        ['es', 'Acceso denegado', 'No tienes permiso para ver la ficha de MSFT.', 'Volver a Research'],
        ['en', 'Access denied', 'You do not have permission to view research on MSFT.', 'Back to research'],
    ] as const)('403: estado y salida seguros en %s', async (locale, title, description, back) => {
        fixture.locale = locale;
        fixture.snapshot.mockRejectedValue(new AppError('Privado: no enviar al navegador', 'RESEARCH_API_ERROR', 403));
        render(await ResearchCompanyPage(props()));
        const main = within(screen.getByRole('main'));
        expect(main.getByRole('heading', { level: 1, name: title })).toBeVisible();
        expect(main.getByText(description)).toBeVisible();
        expect(main.getByRole('link', { name: back })).toHaveAttribute('href', '/research');
        expect(main.getAllByRole('link')).toHaveLength(1);
        expect(main.queryByText(/privado/i)).not.toBeInTheDocument();
    });
    it('401 del motor: conserva el error, no presupone que haya caducado la sesión web', async () => {
        const error = new AppError('Backend signature rejected', 'RESEARCH_API_ERROR', 401);
        fixture.snapshot.mockRejectedValue(error);
        await expect(ResearchCompanyPage(props())).rejects.toBe(error);
    });
    it('503: conserva la indisponibilidad y el destino de reintento', async () => {
        fixture.snapshot.mockRejectedValue(new AppError('Unavailable', 'RESEARCH_API_ERROR', 503));
        const result = await ResearchCompanyPage(props());
        expect(result).toMatchObject({ type: BackendOffline, props: { retryHref: '/research/MSFT' } });
    });
});
