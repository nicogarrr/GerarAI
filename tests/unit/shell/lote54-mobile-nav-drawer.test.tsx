import { fireEvent, render, screen, cleanup } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { createRef } from 'react';

const m = vi.hoisted(() => ({ openBrain: vi.fn() }));
vi.mock('next/navigation', () => ({ usePathname: () => '/', useSearchParams: () => new URLSearchParams(), useRouter: () => ({ push: vi.fn(), prefetch: vi.fn(), refresh: vi.fn() }) }));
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

const setup = () => {
    const onClose = vi.fn();
    const triggerRef = createRef<HTMLButtonElement>();
    render(<MobileNavDrawer onClose={onClose} triggerRef={triggerRef} />);
    return onClose;
};

describe('MobileNavDrawer (lote 54)', () => {
    it('monta el dialog nativo con titulo, nav y boton de cierre', () => {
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

    it('sin buscador duplicado: la paleta vive en la cabecera, no en el cajón', () => {
        setup();
        const drawer = document.getElementById('mobile-nav-drawer') as HTMLElement;
        expect(drawer.querySelector('[data-testid="search-command-trigger"]')).toBeNull();
    });

    it('acordeón de hubs: siete destinos y solo un hub despliega hijos', () => {
        setup();
        const drawer = document.getElementById('mobile-nav-drawer') as HTMLElement;
        // pathname '/' no pertenece a ningún hub: todo plegado, 7 hubs.
        const toggles = drawer.querySelectorAll('button[aria-expanded]');
        expect(toggles.length).toBe(6); // Inicio no tiene hijos ni chevron
        expect([...toggles].every((button) => button.getAttribute('aria-expanded') === 'false')).toBe(true);
        expect(drawer.querySelector('a[href="/alerts"]')).toBeNull();
        fireEvent.click(screen.getByRole('button', { name: /Desplegar Cartera/ }));
        expect(drawer.querySelector('a[href="/alerts"]')).toBeTruthy();
        expect(screen.getByRole('button', { name: /Plegar Cartera/ }).getAttribute('aria-expanded')).toBe('true');
        // La demo no vive en el lateral (duplicaba el menú del avatar).
        expect(drawer.querySelector('a[href="/paper-trading"]')).toBeNull();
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
