import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import SocialSignInButtons from '@/components/auth/SocialSignInButtons';

afterEach(() => {
    vi.restoreAllMocks();
});

describe('SocialSignInButtons', () => {
    it('sin proveedores configurados no pinta ningún botón', () => {
        const { container } = render(<SocialSignInButtons providers={[]} />);
        expect(container).toBeEmptyDOMElement();
    });

    it('solo pinta los proveedores configurados, con aceptación legal', () => {
        render(<SocialSignInButtons providers={['google', 'apple']} />);
        expect(screen.getByRole('button', { name: 'Continuar con Google' })).toBeInTheDocument();
        expect(screen.getByRole('button', { name: 'Continuar con Apple' })).toBeInTheDocument();
        expect(screen.queryByRole('button', { name: 'Continuar con GitHub' })).not.toBeInTheDocument();
        expect(screen.getByText(/Al continuar aceptas/)).toBeInTheDocument();
        expect(screen.getByText(/tu cuenta se crea automáticamente/)).toBeInTheDocument();
        // Móvil: botones de 48px y enlaces legales de 44px a 16px.
        expect(screen.getByRole('button', { name: 'Continuar con Google' })).toHaveClass('min-h-12', 'text-base');
        expect(screen.getByRole('link', { name: 'Términos de uso' })).toHaveClass('min-h-11');
        expect(screen.getByRole('link', { name: 'Política de privacidad' })).toHaveClass('min-h-11');
    });

    it('arranca el flujo en /api/auth/sign-in/social y redirige al proveedor', async () => {
        const assign = vi.fn();
        vi.stubGlobal('location', { assign });
        const fetchMock = vi.fn(async () => ({
            ok: true,
            json: async () => ({ url: 'https://accounts.google.com/o/oauth2/v2/auth?x=1' }),
        }));
        vi.stubGlobal('fetch', fetchMock);
        render(<SocialSignInButtons providers={['google']} callbackURL="/inicio" />);
        fireEvent.click(screen.getByRole('button', { name: 'Continuar con Google' }));
        await waitFor(() => expect(assign).toHaveBeenCalledWith('https://accounts.google.com/o/oauth2/v2/auth?x=1'));
        expect(fetchMock).toHaveBeenCalledWith('/api/auth/sign-in/social', expect.objectContaining({
            method: 'POST',
            body: JSON.stringify({ provider: 'google', callbackURL: '/inicio', errorCallbackURL: '/sign-in' }),
        }));
    });

    it('si el arranque falla, lo dice en pantalla y no redirige', async () => {
        vi.stubGlobal('fetch', vi.fn(async () => ({ ok: false, json: async () => ({}) })));
        render(<SocialSignInButtons providers={['github']} />);
        fireEvent.click(screen.getByRole('button', { name: 'Continuar con GitHub' }));
        expect(await screen.findByRole('alert')).toHaveTextContent(/No se pudo iniciar la conexión/);
        expect(screen.getByRole('button', { name: 'Continuar con GitHub' })).toBeEnabled();
    });
});
