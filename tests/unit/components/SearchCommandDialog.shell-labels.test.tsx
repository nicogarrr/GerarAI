import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import SearchCommandDialog from '@/components/SearchCommandDialog';
import { flattenNavItems, NAV_SECTIONS } from '@/lib/constants';
import { LocaleProvider } from '@/lib/i18n/client';
import { translateMessage } from '@/lib/i18n/translate';

const push = vi.hoisted(() => vi.fn());
vi.mock('next/navigation', () => ({ useRouter: () => ({ push, prefetch: vi.fn() }) }));
vi.mock('@/lib/actions/finnhub.actions', () => ({
    searchStocksWithStatus: vi.fn().mockResolvedValue({ status: 'ok', stocks: [] }),
}));
vi.mock('@/lib/search/popular-stocks-fetch', () => ({
    fetchPopularStocks: vi.fn().mockResolvedValue({ status: 'ok', stocks: [] }),
}));
vi.mock('@/lib/popular-stocks-loader', () => ({ loadPopularStocks: vi.fn().mockResolvedValue([]) }));
vi.mock('@/lib/search/priority-symbols-fetch', () => ({
    fetchPrioritySymbols: vi.fn().mockResolvedValue({ portfolio: [], watchlist: [] }),
}));
vi.mock('@/lib/search/search-command-store', () => ({ closeSearchCommand: vi.fn() }));

const marketRoutes = [
    ['/hoy', 'markets.hoy.metaTitle', 'markets.hoy.metaDescription'],
    ['/resumenes', 'markets.resumenes.metaTitle', 'markets.resumenes.metaDescription'],
] as const;

const aliasRoutes = [
    ['/knowledge', 'knowledge.documentTypes.personalNote'],
    ['/propicks/estrategias', 'research.goals.title'],
] as const;

describe.each(['es', 'en'] as const)('navegación compartida (%s)', (locale) => {
    it.each(marketRoutes)('conserva el texto y el hub de %s en menú y paleta', (href, title, description) => {
        const menu = flattenNavItems(NAV_SECTIONS).find((item) => item.href === href);
        const route = flattenNavItems().find((item) => item.href === href);
        expect(translateMessage(locale, menu!.labelKey)).toBe(translateMessage(locale, title));
        expect(translateMessage(locale, route!.labelKey)).toBe(translateMessage(locale, title));
        expect(translateMessage(locale, route!.descriptionKey!)).toBe(translateMessage(locale, description));
        expect(route?.hub).toBe('/mercados');
    });

    it.each(aliasRoutes)('encuentra %s por su alias anterior y conserva el destino', async (href, copy) => {
        push.mockClear();
        const route = flattenNavItems().find((item) => item.href === href)!;
        const alias = translateMessage(locale, copy);
        const label = translateMessage(locale, route.labelKey);
        render(<LocaleProvider locale={locale}><SearchCommandDialog open initialStocks={[]} getFocusTarget={() => null} /></LocaleProvider>);
        fireEvent.change(screen.getByRole('combobox'), { target: { value: alias } });
        const option = (await screen.findAllByRole('option')).find((row) => row.textContent?.includes(label));
        expect(option).toBeDefined();
        fireEvent.click(option!);
        expect(push).toHaveBeenCalledWith(href);
    });
});
