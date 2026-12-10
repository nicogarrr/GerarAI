import { fireEvent, render, screen, cleanup } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { createRef } from 'react';

const m = vi.hoisted(() => ({ openBrain: vi.fn() }));
vi.mock('next/navigation', () => ({ usePathname: () => '/', useRouter: () => ({ push: vi.fn(), refresh: vi.fn() }) }));
vi.mock('@/lib/brain/open-brain', () => ({ openBrain: m.openBrain }));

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
