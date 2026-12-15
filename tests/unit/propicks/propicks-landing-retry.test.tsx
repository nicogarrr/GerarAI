import { render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import ProPicksPage from '@/app/(root)/propicks/page';
import { AppError } from '@/lib/types/errors';

const { loadPicks } = vi.hoisted(() => ({ loadPicks: vi.fn() }));
vi.mock('@/lib/actions/proPicks.actions', () => ({
    generateEnhancedProPicksWithRun: loadPicks,
    getAvailableStrategies: async () => [],
}));
vi.mock('@/lib/actions/watchlist.actions', () => ({ getWatchlistState: async () => ({ items: [] }) }));
vi.mock('@/lib/i18n/server', () => ({ getLocale: async () => 'es', getT: async () => (key: string) => key }));
vi.mock('@/components/proPicks/ProPicksTabs', () => ({
    default: ({ initialTab }: { initialTab: string }) => <h1>{initialTab}</h1>,
}));

const page = (params: Record<string, string | string[] | undefined>) => ProPicksPage({ searchParams: Promise.resolve(params) });

beforeEach(() => {
    loadPicks.mockReset();
    loadPicks.mockRejectedValue(new AppError('fixture timeout', 'EXTERNAL_API_ERROR'));
});

describe('Reintentar carga inicial de ProPicks', () => {
    it.each(['joyas', 'deepvalue', 'radar'])('reabre la vista de lectura %s tras recuperar el motor', async (tab) => {
        const failed = render(await page({ tab, strategy: 'irrelevant', ignored: 'drop' }));
        expect(screen.getByRole('alert')).toBeVisible();
        const retry = screen.getByRole('link', { name: /Reintentar/i });
        expect(retry.tagName).toBe('A');
        expect(retry.getAttribute('href')).toBe(`/propicks?tab=${tab}`);
        const next = new URL(retry.getAttribute('href')!, 'http://localhost');
        failed.unmount();
        loadPicks.mockResolvedValue({ picks: [] });
        render(await page(Object.fromEntries(next.searchParams)));
        expect(screen.getByRole('heading', { name: tab })).toBeVisible();
    });

    it('preserva filtros conocidos de DCA y elimina otros parámetros', async () => {
        render(await page({ tab: 'oportunidades', dcaPage: '3', dcaQ: 'A B', unknown: 'test' }));
        expect(screen.getByRole('link', { name: /Reintentar/i })).toHaveAttribute('href', '/propicks?tab=oportunidades&dcaPage=3&dcaQ=A+B');
    });

    it.each([undefined, 'invalid', ['joyas', 'radar']])('no reenvía una pestaña inválida o ambigua: %j', async (tab) => {
        render(await page({ tab }));
        expect(screen.getByRole('link', { name: /Reintentar/i })).toHaveAttribute('href', '/propicks');
    });
});
