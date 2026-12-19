import { act, fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ push: vi.fn(), resetPasswordWithToken: vi.fn(), requestPasswordReset: vi.fn() }));
vi.mock('next/navigation', () => ({ useRouter: () => ({ push: mocks.push }) }));
vi.mock('@/lib/actions/password.actions', () => ({
    resetPasswordWithToken: mocks.resetPasswordWithToken,
    requestPasswordReset: mocks.requestPasswordReset,
}));

import ForgotPasswordForm from '@/components/auth/ForgotPasswordForm';
import ResetPasswordForm from '@/components/auth/ResetPasswordForm';

beforeEach(() => { mocks.resetPasswordWithToken.mockReset(); mocks.requestPasswordReset.mockReset(); });

describe('Restablecer contraseña: errores accesibles', () => {
    async function submitWithError(message: string) {
        mocks.resetPasswordWithToken.mockResolvedValue({ success: false, message });
        render(<ResetPasswordForm token="tok123" linkError={false} />);
        const next = screen.getByLabelText('Contraseña nueva');
        fireEvent.change(next, { target: { value: 'abcdefgh' } });
        fireEvent.change(screen.getByLabelText('Repite la contraseña nueva'), { target: { value: 'otra-cosa' } });
        await act(async () => { fireEvent.submit(next.closest('form') as HTMLFormElement); });
        return next;
    }

    it('un rechazo enlaza el aviso a ambos campos y devuelve el foco a la contraseña nueva', async () => {
        const next = await submitWithError('Las contraseñas no coinciden.');
        const alert = screen.getByRole('alert');
        expect(alert).toHaveTextContent('Las contraseñas no coinciden.');
        expect(alert.id).toBeTruthy();
        expect(next.getAttribute('aria-describedby')).toContain(alert.id);
        expect(screen.getByLabelText('Repite la contraseña nueva').getAttribute('aria-describedby')).toBe(alert.id);
        expect(next).toHaveFocus();
    });

    it('en éxito no se llama a focus() (el campo se deshabilita y se redirige)', async () => {
        vi.useFakeTimers({ shouldAdvanceTime: true });
        try {
            mocks.resetPasswordWithToken.mockResolvedValue({ success: true, message: 'Contraseña actualizada.' });
            render(<ResetPasswordForm token="tok123" linkError={false} />);
            const next = screen.getByLabelText('Contraseña nueva');
            fireEvent.change(next, { target: { value: 'abcdefgh' } });
            fireEvent.change(screen.getByLabelText('Repite la contraseña nueva'), { target: { value: 'abcdefgh' } });
            const focus = vi.spyOn(HTMLInputElement.prototype, 'focus');
            await act(async () => { fireEvent.submit(next.closest('form') as HTMLFormElement); });
            expect(screen.getByRole('status')).toHaveTextContent('Contraseña actualizada.');
            expect(focus).not.toHaveBeenCalled();
            focus.mockRestore();
        } finally {
            vi.useRealTimers();
        }
    });

    it('sin error la contraseña nueva solo enlaza su pista y la repetición no enlaza nada', () => {
        render(<ResetPasswordForm token="tok123" linkError={false} />);
        const hint = document.getElementById('reset-new-password-hint');
        expect(hint).not.toBeNull();
        expect(screen.getByLabelText('Contraseña nueva').getAttribute('aria-describedby')).toBe(hint!.id);
        expect(screen.getByLabelText('Repite la contraseña nueva')).not.toHaveAttribute('aria-describedby');
    });

    it('un fallo de red también avisa, enlaza y enfoca', async () => {
        mocks.resetPasswordWithToken.mockRejectedValue(new Error('x'));
        render(<ResetPasswordForm token="tok123" linkError={false} />);
        const next = screen.getByLabelText('Contraseña nueva');
        fireEvent.change(next, { target: { value: 'abcdefgh' } });
        fireEvent.change(screen.getByLabelText('Repite la contraseña nueva'), { target: { value: 'abcdefgh' } });
        await act(async () => { fireEvent.submit(next.closest('form') as HTMLFormElement); });
        expect(next.getAttribute('aria-describedby')).toContain(screen.getByRole('alert').id);
        expect(next).toHaveFocus();
    });

    it('los campos y el botón miden al menos 44 px', () => {
        render(<ResetPasswordForm token="tok123" linkError={false} />);
        expect(screen.getByLabelText('Contraseña nueva')).toHaveClass('min-h-11');
        expect(screen.getByLabelText('Repite la contraseña nueva')).toHaveClass('min-h-11');
        expect(screen.getByRole('button', { name: /Guardar contraseña/ })).toHaveClass('min-h-11');
    });
});

describe('Recuperar contraseña: errores accesibles', () => {
    it('un error del servidor enlaza el aviso al email; un resultado neutro no', async () => {
        mocks.requestPasswordReset.mockResolvedValueOnce({ kind: 'error', message: 'Demasiados intentos.' });
        render(<ForgotPasswordForm emailConfigured supportEmail="" />);
        const email = screen.getByLabelText('Email de la cuenta');
        expect(email).not.toHaveAttribute('aria-describedby');
        fireEvent.change(email, { target: { value: 'a@b.es' } });
        await act(async () => { fireEvent.submit(email.closest('form') as HTMLFormElement); });
        const alert = screen.getByRole('alert');
        expect(email.getAttribute('aria-describedby')).toBe(alert.id);
        mocks.requestPasswordReset.mockResolvedValueOnce({ kind: 'neutral', message: 'Revisa tu correo.' });
        await act(async () => { fireEvent.submit(email.closest('form') as HTMLFormElement); });
        expect(screen.getByRole('status')).toHaveTextContent('Revisa tu correo.');
        expect(email).not.toHaveAttribute('aria-describedby');
    });
});
