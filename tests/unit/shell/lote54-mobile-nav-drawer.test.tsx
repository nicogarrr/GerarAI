import { fireEvent, render, screen, cleanup, within } from '@testing-library/react';
import { afterAll, afterEach, describe, expect, it, vi } from 'vitest';
import { createRef } from 'react';

const m = vi.hoisted(() => ({ openBrain: vi.fn() }));
vi.mock('next/navigation', () => ({ usePathname: () => '/', useRouter: () => ({ push: vi.fn(), prefetch: vi.fn(), refresh: vi.fn() }) }));
vi.mock('@/lib/brain/open-brain', () => ({ openBrain: m.openBrain }));
vi.mock('@/lib/actions/finnhub.actions', () => ({
    searchStocksWithStatus: vi.fn(async () => []),
}));
vi.mock('@/lib/search/popular-stocks-fetch', () => ({
    fetchPopularStocks: vi.fn(async () => ({ status: 'ok' as const, stocks: [] })),
}));
vi.mock('@/lib/popular-stocks-loader', () => ({ loadPopularStocks: vi.fn(async () => []), warmPopularStocks: vi.fn() }));

window.matchMedia = window.matchMedia || ((q: string) => ({ matches: false, media: q, addEventListener: () => {}, removeEventListener: () => {}, addListener: () => {}, removeListener: () => {}, onchange: null, dispatchEvent: () => false })) as unknown as typeof window.matchMedia;

import MobileNavDrawer from '@/components/MobileNavDrawer';

afterEach(cleanup);
// Drenar el chunk diferido del buscador antes del teardown (ver #3992/#3995).
afterAll(async () => { await import('@/components/SearchCommandDialog'); });

const setup = () => {
    const onClose = vi.fn();
    const triggerRef = createRef<HTMLButtonElement>();
    render(<MobileNavDrawer onClose={onClose} triggerRef={triggerRef} />);
    return onClose;
};

describe('MobileNavDrawer (lote 54)', () => {
    it('monta el dialog nativo con titulo, buscador, nav y boton de cierre', () => {
        setup();
        const dialog = document.getElementById('mobile-nav-drawer') as HTMLDialogElement;
        expect(dialog).toBeTruthy();
        expect(dialog.getAttribute('aria-labelledby')).toBe('mobile-nav-title');
        expect(screen.getByText('Menú de navegación')).toBeTruthy();
        expect(screen.getByRole('button', { name: 'Cerrar menú de navegación' })).toBeTruthy();
    });

    it('el boton de cerrar cierra el dialog y propaga onClose', () => {
        const onClose = setup();
        fireEvent.click(screen.getByRole('button', { name: 'Cerrar menú de navegación' }));
        expect(onClose).toHaveBeenCalled();
    });

    it('el boton de Cerebro cierra el drawer y abre el Cerebro', () => {
        const onClose = setup();
        fireEvent.click(screen.getByRole('button', { name: /Cerebro/ }));
        expect(m.openBrain).toHaveBeenCalledTimes(1);
        expect(onClose).toHaveBeenCalled();
    });

    it('el contenido del buscador cae DENTRO de #mobile-nav-drawer, no en body (pin del auditor)', async () => {
        // Sin setPortalContainer(node) el portal de Radix caeria en
        // document.body, inerte dentro del <dialog> modal.
        setup();
        fireEvent.click(await screen.findByTestId('search-command-trigger'));
        const input = await screen.findByPlaceholderText('Buscar acciones o comando «ASTS FA»...');
        const drawer = document.getElementById('mobile-nav-drawer') as HTMLElement;
        expect(drawer.contains(input)).toBe(true);
    });

    it('las sugerencias de initialStocks se ven sin teclear (pin del auditor)', async () => {
        const onClose = vi.fn();
        const triggerRef = createRef<HTMLButtonElement>();
        const initialStocks = [
            { symbol: 'ASTS', name: 'AST SpaceMobile, Inc.' },
        ] as unknown as StockWithWatchlistStatus[];
        render(<MobileNavDrawer onClose={onClose} triggerRef={triggerRef} initialStocks={initialStocks} />);
        fireEvent.click(await screen.findByTestId('search-command-trigger'));
        const drawer = document.getElementById('mobile-nav-drawer') as HTMLElement;
        await screen.findByPlaceholderText('Buscar acciones o comando «ASTS FA»...');
        expect(await within(drawer).findByText('AST SpaceMobile, Inc.')).toBeTruthy();
        expect(within(drawer).getByText(/ASTS/)).toBeTruthy();
    });

    it('clic en un enlace del nav cierra; clic en zona sin enlace NO cierra', () => {
        const onClose = setup();
        const nav = document.querySelector('#mobile-nav-drawer nav') as HTMLElement;
        fireEvent.click(nav);
        expect(onClose).not.toHaveBeenCalled();
        const link = nav.querySelector('a[href]') as HTMLElement;
        expect(link).toBeTruthy();
        fireEvent.click(link);
        expect(onClose).toHaveBeenCalled();
    });
});
