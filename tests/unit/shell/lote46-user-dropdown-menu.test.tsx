import { fireEvent, render, screen, waitFor, cleanup } from '@testing-library/react';
import { beforeEach, afterEach, describe, expect, it, vi } from 'vitest';

const m = vi.hoisted(() => ({
    push: vi.fn(),
    refresh: vi.fn(),
    signOut: vi.fn(async () => ({ success: true })),
    toastError: vi.fn(),
}));
vi.mock('next/navigation', () => ({ useRouter: () => ({ push: m.push, refresh: m.refresh }) }));
vi.mock('@/lib/actions/auth.actions', () => ({ signOut: m.signOut }));
vi.mock('@/lib/lazy-toast', () => ({ lazyToast: { error: m.toastError } }));

import UserDropdownMenu from '@/components/UserDropdownMenu';

const user = { name: 'Nico', email: 'nico@example.com' } as unknown as User;

beforeEach(() => {
    vi.clearAllMocks();
    m.signOut.mockImplementation(async () => ({ success: true }));
});
afterEach(cleanup);

describe('UserDropdownMenu (lote 46)', () => {
    it('cabecera con nombre y email del usuario', () => {
        render(<UserDropdownMenu user={user} initiallyOpen />);
        // El nombre aparece en el trigger (aria-hidden) y en la cabecera del menu
        expect(screen.getAllByText('Nico').length).toBeGreaterThanOrEqual(2);
        expect(screen.getByText('nico@example.com')).toBeTruthy();
    });

    it.each([
        ['Modelo de IA', '/settings/ia'],
        ['Exportación', '/export'],
        ['Mi cuenta demo', '/paper-trading'],
        ['Ajustes', '/settings'],
        ['Seguridad', '/security'],
    ])('%s conserva el destino nativo %s y admite abrir en otra pestaña', async (label, path) => {
        render(<UserDropdownMenu user={user} initiallyOpen />);
        const item = await screen.findByRole('menuitem', { name: label });
        expect(item.tagName).toBe('A');
        expect(item).toHaveAttribute('href', path);
        expect(item.querySelector('a,button')).toBeNull();
        expect(m.push).not.toHaveBeenCalled();
    });

    it('sin «Ayuda»: ya va en el lateral y en el cajón móvil, no se triplica', () => {
        render(<UserDropdownMenu user={user} initiallyOpen />);
        expect(screen.queryByRole('menuitem', { name: 'Ayuda' })).toBeNull();
    });

    it('privacidad es una opción marcable, no un enlace, y no cierra el menú', () => {
        render(<UserDropdownMenu user={user} initiallyOpen />);
        const toggle = screen.getByRole('menuitemcheckbox', { name: /modo privacidad/i });
        expect(toggle).not.toHaveAttribute('href');
        expect(toggle).toHaveAttribute('aria-checked', 'false');
        fireEvent.click(toggle);
        expect(toggle).toHaveAttribute('aria-checked', 'true');
        expect(document.documentElement.dataset.privacyMode).toBe('on');
        fireEvent.keyDown(toggle, { key: 'Enter' });
        expect(toggle).toHaveAttribute('aria-checked', 'false');
        expect(document.documentElement.dataset.privacyMode).toBe('off');
        expect(screen.getByRole('menu')).toBeVisible();
        expect(m.push).not.toHaveBeenCalled();
        expect(m.signOut).not.toHaveBeenCalled();
    });

    it('cierre de sesion con exito: navega a /sign-in y refresca', async () => {
        render(<UserDropdownMenu user={user} initiallyOpen />);
        fireEvent.click(await screen.findByRole('menuitem', { name: 'Cerrar sesión' }));
        await waitFor(() => expect(m.push).toHaveBeenCalledWith('/sign-in'));
        expect(m.refresh).toHaveBeenCalled();
    });

    it('cierre de sesion fallido: NO navega y avisa con el error del servidor', async () => {
        m.signOut.mockImplementation(async () => ({ success: false, error: 'sesion caducada' }));
        render(<UserDropdownMenu user={user} initiallyOpen />);
        fireEvent.click(await screen.findByRole('menuitem', { name: 'Cerrar sesión' }));
        await waitFor(() => expect(m.toastError).toHaveBeenCalledWith(
            'No se pudo cerrar la sesión',
            { description: 'sesion caducada' },
        ));
        expect(m.push).not.toHaveBeenCalled();
        expect(m.refresh).not.toHaveBeenCalled();
    });

    it('cierre de sesion que lanza: NO navega y avisa con la descripcion generica', async () => {
        m.signOut.mockImplementation(async () => { throw new Error('red caida'); });
        render(<UserDropdownMenu user={user} initiallyOpen />);
        fireEvent.click(await screen.findByRole('menuitem', { name: 'Cerrar sesión' }));
        await waitFor(() => expect(m.toastError).toHaveBeenCalledWith(
            'No se pudo cerrar la sesión',
            { description: 'Recarga la página e inténtalo de nuevo.' },
        ));
        expect(m.push).not.toHaveBeenCalled();
    });
});
