import { act, render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';

const fixtures = vi.hoisted(() => ({ locale: 'es' }));
vi.mock('next/headers', () => ({ cookies: async () => ({ get: () => ({ value: fixtures.locale }) }), headers: async () => new Headers() }));
vi.mock('@/lib/actions/live-quotes.actions', () => ({ getLiveMarketGroup: async () => null }));
vi.mock('@/lib/actions/market.actions', () => ({ getMarketMoversResult: async () => ({ data: null, error: true }) }));

import DiscoverMarketBlock from '@/components/discover/DiscoverMarketBlock';
import { HubChildren } from '@/components/layout/HubChildren';
import { LocaleProvider } from '@/lib/i18n/client';

it.each([
    ['es', 'Abrir mercado', 'Explorar acciones'],
    ['en', 'Open market', 'Explore stocks'],
] as const)('mantiene separados el destino de Mercado y el screener (%s)', async (locale, marketLabel, screenerLabel) => {
    fixtures.locale = locale;
    const market = await DiscoverMarketBlock();
    await act(async () => { render(<LocaleProvider locale={locale}>{market}<HubChildren hubHref="/discover" /></LocaleProvider>); });
    expect(screen.getByRole('link', { name: marketLabel, exact: true })).toHaveAttribute('href', '/mercados');
    expect(screen.getByRole('link', { name: new RegExp(`^${screenerLabel}`) })).toHaveAttribute('href', '/screener');
});
