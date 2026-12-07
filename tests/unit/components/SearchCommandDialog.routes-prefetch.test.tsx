import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const push = vi.fn();
const prefetch = vi.fn();
vi.mock('next/navigation', () => ({ useRouter: () => ({ push, prefetch }) }));
vi.mock('@/lib/actions/finnhub.actions', () => ({
    searchStocksWithStatus: vi.fn().mockResolvedValue({ status: 'ok', stocks: [] }),
}));
vi.mock('@/lib/search/popular-stocks-fetch', () => ({
    fetchPopularStocks: vi.fn().mockResolvedValue({ status: 'ok', stocks: [] }),
}));
import { LocaleProvider } from '@/lib/i18n/client';
import SearchCommandDialog from '@/components/SearchCommandDialog';
import { ROUTE_CATALOG, flattenNavItems } from '@/lib/constants';
import { createTranslator } from '@/lib/i18n/translate';

const t = createTranslator('en');
const open = () => render(
    <LocaleProvider locale="en"><SearchCommandDialog open initialStocks={[]} getFocusTarget={() => null} /></LocaleProvider>,
);

beforeEach(() => { push.mockReset(); prefetch.mockReset(); });

describe('buscador global: destinos de navegación', () => {
    const singles = ROUTE_CATALOG.filter((s) => s.items.length === 1);

    it('el catálogo tiene secciones de un solo destino (las que antes se ocultaban)', () => {
        expect(singles.length).toBeGreaterThan(0);
    });

    it('las secciones de un solo destino aparecen como opciones navegables', () => {
        open();
        for (const section of singles) {
            for (const item of flattenNavItems([section])) {
                expect(screen.getByRole('option', { name: t(item.labelKey) })).toBeInTheDocument();
            }
        }
    });

    it('elegir un destino de sección única navega a su ruta', () => {
        open();
        const item = flattenNavItems([singles[0]])[0];
        fireEvent.click(screen.getByRole('option', { name: t(item.labelKey) }));
        expect(push).toHaveBeenCalledWith(item.href);
    });

    it('pasar el ratón por un destino precarga exactamente su ruta, y solo esa', () => {
        open();
        const item = flattenNavItems([ROUTE_CATALOG[0]])[0];
        fireEvent.mouseEnter(screen.getByRole('option', { name: t(item.labelKey) }));
        expect(prefetch).toHaveBeenCalledTimes(1);
        expect(prefetch).toHaveBeenCalledWith(item.href);
    });

    it('sin pasar el ratón no se precarga ninguna ruta de navegación', () => {
        open();
        expect(prefetch).not.toHaveBeenCalled();
    });
});
