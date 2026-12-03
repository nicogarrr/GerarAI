import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const { push, refresh } = vi.hoisted(() => ({ push: vi.fn(), refresh: vi.fn() }));
vi.mock('next/navigation', () => ({ useRouter: () => ({ push, refresh }) }));
vi.mock('@/lib/actions/auth.actions', () => ({ signInWithEmail: vi.fn(), verifyTwoFactorTotp: vi.fn() }));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

import { signInWithEmail, verifyTwoFactorTotp } from '@/lib/actions/auth.actions';
import { toast } from 'sonner';
import SignInForm from '@/components/forms/SignInForm';

const mockSignIn = vi.mocked(signInWithEmail);
const mockVerify = vi.mocked(verifyTwoFactorTotp);
const mockToastError = vi.mocked(toast.error);

const EMAIL = 'nico@gerarai.com';
const PASSWORD = 'supersecreta';

async function submitCredentials() {
    fireEvent.change(screen.getByLabelText('Email'), { target: { value: EMAIL } });
    fireEvent.change(screen.getByLabelText('Contraseña'), { target: { value: PASSWORD } });
    fireEvent.click(screen.getByRole('button', { name: 'Iniciar sesión' }));
    await waitFor(() => expect(mockSignIn).toHaveBeenCalled());
}

describe('SignInForm: errores accesibles', () => {
    beforeEach(() => { vi.clearAllMocks(); });

    it('credenciales rechazadas: alerta persistente, foco en la contraseña y sin toast', async () => {
        mockSignIn.mockResolvedValue({ success: false, error: 'Credenciales incorrectas' });
        render(<SignInForm passwordResetAvailable={false} />);
        await submitCredentials();
        const alert = await screen.findByRole('alert');
        expect(alert).toHaveTextContent('No se pudo iniciar sesión');
        expect(alert).toHaveTextContent('Credenciales incorrectas');
        await waitFor(() => expect(screen.getByLabelText('Contraseña')).toHaveFocus());
        expect(mockToastError).not.toHaveBeenCalled();
    });

    it('un reintento correcto quita la alerta', async () => {
        mockSignIn.mockResolvedValueOnce({ success: false, error: 'Credenciales incorrectas' });
        render(<SignInForm passwordResetAvailable={false} />);
        await submitCredentials();
        await screen.findByRole('alert');
        mockSignIn.mockResolvedValueOnce({ success: true });
        fireEvent.click(screen.getByRole('button', { name: 'Iniciar sesión' }));
        await waitFor(() => expect(screen.queryByRole('alert')).toBeNull());
        await waitFor(() => expect(push).toHaveBeenCalled());
    });

    it('una cuenta pendiente no deja alerta de error', async () => {
        mockSignIn.mockResolvedValue({ success: false, code: 'AUTH_ENDPOINT_ACCOUNT_PENDING' });
        render(<SignInForm passwordResetAvailable={false} />);
        await submitCredentials();
        await screen.findByText('Cuenta creada. Pendiente de aprobación');
        expect(screen.queryByRole('alert')).toBeNull();
    });

    it('código de dos pasos rechazado: alerta, foco en el código, y volver la descarta', async () => {
        mockSignIn.mockResolvedValue({ success: false, twoFactorRequired: true });
        mockVerify.mockResolvedValue({ success: false, error: 'Código caducado' });
        render(<SignInForm passwordResetAvailable={false} />);
        await submitCredentials();
        await screen.findByText('Verificación en dos pasos');
        fireEvent.change(screen.getByLabelText('Código de autenticación'), { target: { value: '123456' } });
        fireEvent.click(screen.getByRole('button', { name: 'Verificar y entrar' }));
        const alert = await screen.findByRole('alert');
        expect(alert).toHaveTextContent('Verificación fallida');
        expect(alert).toHaveTextContent('Código caducado');
        await waitFor(() => expect(screen.getByLabelText('Código de autenticación')).toHaveFocus());
        expect(mockToastError).not.toHaveBeenCalled();
        fireEvent.click(screen.getByRole('button', { name: /volver|atrás|otra cuenta/i }));
        expect(await screen.findByText('Bienvenido de nuevo')).toBeInTheDocument();
        expect(screen.queryByRole('alert')).toBeNull();
    });

    it('excepción en el login: alerta y foco en la contraseña', async () => {
        mockSignIn.mockRejectedValueOnce(new Error('red caída'));
        render(<SignInForm passwordResetAvailable={false} />);
        fireEvent.change(screen.getByLabelText('Email'), { target: { value: EMAIL } });
        fireEvent.change(screen.getByLabelText('Contraseña'), { target: { value: PASSWORD } });
        fireEvent.click(screen.getByRole('button', { name: 'Iniciar sesión' }));
        const alert = await screen.findByRole('alert');
        expect(alert).toHaveTextContent('No se pudo iniciar sesión');
        expect(alert).toHaveTextContent('red caída');
        await waitFor(() => expect(screen.getByLabelText('Contraseña')).toHaveFocus());
    });

    it('excepción en el código 2FA: alerta y foco en el código', async () => {
        mockSignIn.mockResolvedValue({ success: false, twoFactorRequired: true });
        mockVerify.mockRejectedValueOnce(new Error('totp caído'));
        render(<SignInForm passwordResetAvailable={false} />);
        await submitCredentials();
        await screen.findByText('Verificación en dos pasos');
        fireEvent.change(screen.getByLabelText('Código de autenticación'), { target: { value: '123456' } });
        fireEvent.click(screen.getByRole('button', { name: 'Verificar y entrar' }));
        const alert = await screen.findByRole('alert');
        expect(alert).toHaveTextContent('Verificación fallida');
        expect(alert).toHaveTextContent('totp caído');
        await waitFor(() => expect(screen.getByLabelText('Código de autenticación')).toHaveFocus());
    });

    it('reintentar el código 2FA quita la alerta vieja mientras verifica', async () => {
        mockSignIn.mockResolvedValue({ success: false, twoFactorRequired: true });
        mockVerify.mockResolvedValueOnce({ success: false, error: 'Código caducado' });
        render(<SignInForm passwordResetAvailable={false} />);
        await submitCredentials();
        await screen.findByText('Verificación en dos pasos');
        fireEvent.change(screen.getByLabelText('Código de autenticación'), { target: { value: '123456' } });
        fireEvent.click(screen.getByRole('button', { name: 'Verificar y entrar' }));
        await screen.findByRole('alert');
        mockVerify.mockReturnValueOnce(new Promise(() => {}));
        fireEvent.click(screen.getByRole('button', { name: 'Verificar y entrar' }));
        await waitFor(() => expect(mockVerify).toHaveBeenCalledTimes(2));
        expect(screen.queryByRole('alert')).toBeNull();
    });
});
