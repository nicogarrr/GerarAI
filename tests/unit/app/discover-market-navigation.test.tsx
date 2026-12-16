import { act, render, screen } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';

const fixtures = vi.hoisted(() => ({ locale: 'es', snapshot: vi.fn(), movers: vi.fn() }));
vi.mock('next/headers', () => ({ cookies: async () => ({ get: () => ({ value: fixtures.locale }) }), headers: async () => new Headers() }));
vi.mock('@/lib/actions/live-quotes.actions', () => ({ getLiveMarketGroup: fixtures.snapshot }));
vi.mock('@/lib/actions/market.actions', () => ({ getMarketMoversResult: fixtures.movers }));

import DiscoverMarketBlock from '@/components/discover/DiscoverMarketBlock';
import { HubChildren } from '@/components/layout/HubChildren';
import { LocaleProvider } from '@/lib/i18n/client';
import { LIVE_INDICES, type LiveQuote, type LiveMarketsResult } from '@/lib/market/live-quotes';

const fetchedAt = Date.parse('2026-12-14T12:15:00Z');
const sp: LiveQuote = {
    ...LIVE_INDICES.find(item => item.symbol === '^GSPC')!,
    price: 5500.12, change: 67.8, changePercent: 1.25, timestamp: fetchedAt / 1000 - 60,
    session: 'regular', currency: 'USD', exchangeName: null, instrumentType: null,
};

function snapshot(...quotes: (LiveQuote | null)[]): LiveMarketsResult {
    return { fetchedAt, groups: [{ key: 'indice', quotes }] };
}

beforeEach(() => {
    fixtures.locale = 'es';
    fixtures.snapshot.mockReset().mockResolvedValue(null);
    fixtures.movers.mockReset().mockResolvedValue({ data: null, error: true });
});

it.each([
    ['es', 'Abrir mercado', 'Explorar acciones'],
    ['en', 'Open market', 'Explore stocks'],
] as const)('mantiene separados el destino de Mercado y el screener (%s)', async (locale, marketLabel, screenerLabel) => {
    fixtures.locale = locale;
    const market = await DiscoverMarketBlock();
    await act(async () => { render(<LocaleProvider locale={locale}>{market}<HubChildren hubHref="/discover" /></LocaleProvider>); });
    expect(screen.getByRole('link', { name: marketLabel })).toHaveAttribute('href', '/mercados');
    expect(screen.getByRole('link', { name: new RegExp(`^${screenerLabel}`) })).toHaveAttribute('href', '/screener');
});

it.each([
    ['es', 'Abrir mercado'],
    ['en', 'Open market'],
] as const)('con una cotización válida hay un solo acceso a Mercado y se conserva la fecha de fuente (%s)', async (locale, label) => {
    fixtures.locale = locale;
    fixtures.snapshot.mockResolvedValue(snapshot(sp, null));
    const market = await DiscoverMarketBlock();
    await act(async () => { render(<LocaleProvider locale={locale}>{market}</LocaleProvider>); });

    expect(screen.getByRole('link', { name: label })).toHaveAttribute('href', '/mercados');
    expect(screen.getByText(/Yahoo Finance.*14\/12\/2026 13:15/)).toBeVisible();
    expect(screen.getByTestId('market-row-freshness')).toHaveTextContent('13:14');
    expect(fixtures.snapshot).toHaveBeenCalledExactlyOnceWith('indice');
});

it.each([
    ['sin cotizaciones', snapshot()],
    ['solo otro índice', snapshot({ ...sp, symbol: '^VIX' })],
    ['sin fecha', snapshot({ ...sp, timestamp: null })],
    ['fecha futura', snapshot({ ...sp, timestamp: fetchedAt / 1000 + 1 })],
] as const)('se puede reintentar un corte inútil sin ocultar movimientos (%s)', async (_, reading) => {
    fixtures.snapshot.mockResolvedValue(reading);
    fixtures.movers.mockResolvedValue({
        data: { session_date: '2026-12-11', gainers: [{ ticker: 'ACME', change_pct: 1.1 }], losers: [] },
        error: null,
    });
    const market = await DiscoverMarketBlock();
    await act(async () => { render(<LocaleProvider locale="es">{market}</LocaleProvider>); });

    expect(screen.getByText(/No se pudieron cargar los índices/)).toBeVisible();
    expect(screen.getByRole('link', { name: 'Reintentar' })).toHaveAttribute('href', '/discover');
    expect(screen.getByRole('link', { name: 'ACME' })).toHaveAttribute('href', '/research/ACME');
    expect(screen.queryByText('+1,25 %')).toBeNull();
});
