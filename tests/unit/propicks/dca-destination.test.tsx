import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { AppError } from '@/lib/types/errors';
import { isNavItemActive, navHubForPathname } from '@/lib/constants';
import { LocaleProvider } from '@/lib/i18n/client';
import ProPicksPage, { generateMetadata } from '@/app/(root)/propicks/page';

const { locale, selection, radar, backtest } = vi.hoisted(() => ({
    locale: { value: 'es' },
    selection: vi.fn(),
    radar: vi.fn(),
    backtest: vi.fn(),
}));
vi.mock('next/headers', () => ({ cookies: async () => ({ get: () => locale }), headers: async () => new Headers() }));
vi.mock('next/navigation', () => ({ useSearchParams: () => new URLSearchParams(location.search) }));
vi.mock('@/lib/actions/proPicks.actions', () => ({ generateEnhancedProPicksWithRun: selection, getAvailableStrategies: async () => [] }));
vi.mock('@/lib/actions/watchlist.actions', () => ({ getWatchlistState: async () => ({ items: [] }) }));
vi.mock('@/lib/actions/propicks-backtest.actions', () => ({ runWalkForwardBacktest: backtest }));
vi.mock('@/lib/actions/propicks-radar-dca.actions', () => ({ getRadarDcaOpportunities: radar }));
vi.mock('@/components/proPicks/EnhancedProPicksContent', () => ({ default: () => <input aria-label="fixture" /> }));

const initialUrl = location.href;
const initialTitle = document.title;
const params = { tab: 'oportunidades', dcaLevel: '4', dcaSector: 'Oil & Gas', dcaPage: '2', dcaOutside: '1', dcaQuality: '1' };
const searchParams = Promise.resolve(params);

beforeEach(() => {
    window.history.replaceState(null, '', '/propicks?' + new URLSearchParams(params));
    locale.value = 'es';
    vi.clearAllMocks();
    selection.mockResolvedValue({ picks: [], passedCount: null });
    radar.mockResolvedValue({
        as_of: '2026-10-31', page: 2, page_size: 20, total: 0, has_more: false, sectors: [], counts_by_level: {},
        coverage: { universe: 8, evaluated: 8, ok: 4, invalid: 0, stale: 0 }, items: [],
    });
});
afterEach(() => {
    window.history.replaceState(null, '', initialUrl);
    document.title = initialTitle;
});

describe('destino de Oportunidades DCA dentro de ProPicks', () => {
    it.each([
        { lang: 'es', title: 'Oportunidades DCA', picks: 'ProPicks IA', current: 'Selección actual', intro: /Señales de precio/ },
        { lang: 'en', title: 'DCA opportunities', picks: 'ProPicks AI', current: 'Current selection', intro: /Price signals/ },
    ] as const)('sincroniza el H1, la ayuda y el título al entrar, salir y volver ($lang)', async ({ lang, title, picks, current, intro }) => {
        locale.value = lang;
        const page = await ProPicksPage({ searchParams });
        render(<LocaleProvider locale={lang}>{page}</LocaleProvider>);
        expect(screen.getByRole('button', { name: title, pressed: true })).toBeVisible();
        expect(await screen.findByRole('region', { name: title })).toBeVisible();
        expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent(title);
        expect(screen.getAllByRole('heading', { name: new RegExp(title) })).toHaveLength(1);
        expect(isNavItemActive('/propicks', '/dca', location.search)).toBe(true);
        const meta = await generateMetadata({ searchParams });
        expect(meta.title).toBe(title);
        expect(meta.description).toMatch(intro);
        document.title = title + ' | GerarAI';
        const info = screen.getByRole('button', { name: new RegExp(': ' + title + '$') });
        fireEvent.click(info);
        expect(await screen.findByText(intro)).toBeVisible();
        fireEvent.click(info);
        fireEvent.click(screen.getByRole('button', { name: current }));
        expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent(picks);
        expect(document.title).toBe(picks + ' | GerarAI');
        expect(new URLSearchParams(location.search).has('tab')).toBe(false);
        expect(isNavItemActive('/propicks', '/propicks', location.search)).toBe(true);
        fireEvent.click(screen.getByRole('button', { name: title }));
        expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent(title);
        expect(document.title).toBe(title + ' | GerarAI');
        expect(Object.fromEntries(new URLSearchParams(location.search))).toEqual(params);
        expect(radar).toHaveBeenLastCalledWith({ page: 2, level: 4, sector: 'Oil & Gas', outsideTracked: true, qualityClear: true });
        expect(selection).toHaveBeenCalledTimes(1);
        expect(backtest).not.toHaveBeenCalled();
    });

    it.each([
        { lang: 'es', quote: 'Cierre ajustado y señal del 29 oct 2026: 0,0011 US$', period: 'sept 2026', valuation: 'valoración del 28 oct 2026' },
        { lang: 'en', quote: 'Adjusted close and signal on Oct 29, 2026: $0.0011', period: 'Sep 2026', valuation: 'valuation on Oct 28, 2026' },
    ] as const)('distingue valoración, cierre subcéntimo, barrido y consulta ($lang)', async ({ lang, quote, period, valuation }) => {
        locale.value = lang;
        radar.mockResolvedValue({
            as_of: '2026-10-31', page: 2, page_size: 20, total: 21, has_more: false, sectors: [], counts_by_level: {},
            coverage: { universe: 21, evaluated: 21, ok: 21, invalid: 0, stale: 0 },
            items: [{
                ticker: 'MICRO', currency: 'USD', level: 4, status: 'forming',
                close: 0.0011, price_date: '2026-10-29', signal_date: '2026-10-29', scan_date: '2026-10-30',
                margin_of_safety: 0.5, margin_as_of: '2026-10-28',
                confirmed_level: 3, confirmed_period: '2026-09', price_verified: false,
            }],
        });
        render(<LocaleProvider locale={lang}>{await ProPicksPage({ searchParams })}</LocaleProvider>);
        const card = (await screen.findByRole('link', { name: 'MICRO' })).closest('li')!;
        expect(card).toHaveTextContent(quote);
        expect(card).toHaveTextContent(valuation);
        expect(card).toHaveTextContent(period);
        expect(card).not.toHaveTextContent(/2026-10-|30 oct|31 oct|Oct 30|Oct 31/);
        expect(card.textContent?.match(/29/g)).toHaveLength(1);
    });

    it('un fallo inicial conserva el destino, la página y solo los filtros DCA al reintentar', async () => {
        selection.mockRejectedValueOnce(new AppError('fixture', 'RESEARCH_API_ERROR', 429));
        render(await ProPicksPage({ searchParams: Promise.resolve({ ...params, strategy: 'value', extra: 'omit' }) }));
        const retry = new URL(screen.getByRole('link', { name: 'Reintentar' }).getAttribute('href')!, location.href);
        expect(retry.pathname).toBe('/propicks');
        expect(Object.fromEntries(retry.searchParams)).toEqual(params);
        expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('Oportunidades DCA');
        expect(screen.getByRole('alert')).toHaveTextContent(/límite de solicitudes/);
        expect(radar).not.toHaveBeenCalled();
    });

    it('un tab ambiguo no presenta como DCA ni la selección ni el reintento', async () => {
        selection.mockRejectedValueOnce(new AppError('fixture', 'EXTERNAL_API_ERROR'));
        const props = { searchParams: Promise.resolve({ tab: ['oportunidades', 'picks'] }) };
        const search = '?tab=oportunidades&tab=picks';
        expect(isNavItemActive('/propicks', '/dca', search)).toBe(false);
        expect(navHubForPathname('/propicks', search)).toBe('/discover');
        expect((await generateMetadata(props)).title).toBe('ProPicks IA');
        render(await ProPicksPage(props));
        expect(screen.getByRole('link', { name: 'Reintentar' })).toHaveAttribute('href', '/propicks');
        expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('ProPicks no se pudo cargar');
    });
});
