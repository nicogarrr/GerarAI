import React from 'react';
import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const { push, resetPasswordWithToken } = vi.hoisted(() => ({ push: vi.fn(), resetPasswordWithToken: vi.fn() }));
vi.mock('next/navigation', () => ({ useRouter: () => ({ push }) }));
vi.mock('@/lib/actions/password.actions', () => ({ resetPasswordWithToken }));

import ResetPasswordForm from '@/components/auth/ResetPasswordForm';
import { LocaleProvider } from '@/lib/i18n/client';

const fillAndSubmit = (next: string, confirm: string) => {
    fireEvent.change(screen.getByLabelText('Contraseña nueva'), { target: { value: next } });
    fireEvent.change(screen.getByLabelText('Repite la contraseña nueva'), { target: { value: confirm } });
    const button = screen.getByRole('button', { name: /Guardar contraseña|Guardando…|Contraseña actualizada/ });
    fireEvent.submit(button.closest('form') as HTMLFormElement);
    return button;
};

describe('ResetPasswordForm: validación ES en cliente (sin bubble nativa)', () => {
    // Medido en prod a 375px (3-dic-2026, token bogus): el submit vacío
    // mostraba la bubble NATIVA del navegador («Please fill out this
    // field.», en el idioma del navegador, no de la app) y tapaba el hint y
    // el segundo campo. Convención del repo (InputField): solo mensajes ES.
    beforeEach(() => { resetPasswordWithToken.mockReset(); });

    it('submit vacío muestra «La contraseña es obligatoria» (ES) como alert, no llama a la acción y enfoca el primer campo', async () => {
        render(<ResetPasswordForm token="tok123" linkError={false} />);
        const form = screen.getByRole('button', { name: 'Guardar contraseña' }).closest('form') as HTMLFormElement;
        expect(form).toHaveAttribute('noValidate');
        fireEvent.submit(form);
        expect(await screen.findByRole('alert')).toHaveTextContent('La contraseña es obligatoria');
        expect(resetPasswordWithToken).not.toHaveBeenCalled();
        expect(document.activeElement).toBe(screen.getByLabelText('Contraseña nueva'));
    });

    it('contraseña nueva corta muestra el mensaje ES de longitud y no llama a la acción', async () => {
        render(<ResetPasswordForm token="tok123" linkError={false} />);
        fillAndSubmit('siete77', 'siete77');  // 7 caracteres: mata mutantes de umbral (<6, <7)
        expect(await screen.findByRole('alert')).toHaveTextContent('La contraseña nueva debe tener entre 8 y 128 caracteres.');
        expect(resetPasswordWithToken).not.toHaveBeenCalled();
        expect(document.activeElement).toBe(screen.getByLabelText('Contraseña nueva'));
    });

    it('contraseña nueva de 129 caracteres muestra el mensaje ES de longitud y no llama a la acción', async () => {
        // El input no tiene maxLength: un pegado de >128 caracteres llega a
        // esta rama (auditor 2, #6614: mutantes >128→>129 y rama eliminada).
        render(<ResetPasswordForm token="tok123" linkError={false} />);
        const larga = 'a'.repeat(129);
        fillAndSubmit(larga, larga);
        expect(await screen.findByRole('alert')).toHaveTextContent('La contraseña nueva debe tener entre 8 y 128 caracteres.');
        expect(resetPasswordWithToken).not.toHaveBeenCalled();
        expect(document.activeElement).toBe(screen.getByLabelText('Contraseña nueva'));
    });

    it('repetición vacía muestra «La contraseña es obligatoria» y enfoca el campo de repetición', async () => {
        render(<ResetPasswordForm token="tok123" linkError={false} />);
        fireEvent.change(screen.getByLabelText('Contraseña nueva'), { target: { value: 'super-secreta-1' } });
        fireEvent.submit(screen.getByRole('button', { name: 'Guardar contraseña' }).closest('form') as HTMLFormElement);
        expect(await screen.findByRole('alert')).toHaveTextContent('La contraseña es obligatoria');
        expect(resetPasswordWithToken).not.toHaveBeenCalled();
        expect(document.activeElement).toBe(screen.getByLabelText('Repite la contraseña nueva'));
    });

    it('una discrepancia enfoca la confirmación y no envía el formulario', async () => {
        resetPasswordWithToken.mockResolvedValue({ success: false, message: 'Las contraseñas no coinciden.' });
        render(<ResetPasswordForm token="tok123" linkError={false} />);
        fillAndSubmit('abcdefgh', 'otra-cosa');
        expect(await screen.findByRole('alert')).toHaveTextContent('Las contraseñas no coinciden.');
        expect(screen.getByLabelText('Repite la contraseña nueva')).toHaveFocus();
        expect(resetPasswordWithToken).not.toHaveBeenCalled();
    });
});

describe('ResetPasswordForm: enlace inválido', () => {
    it('sin token no muestra el formulario y enlaza a pedir uno nuevo', () => {
        render(<ResetPasswordForm token="" linkError={false} />);
        expect(screen.getByText(/El enlace no es válido o ha caducado/)).toBeInTheDocument();
        const retry = screen.getByRole('link', { name: 'restablecer contraseña' });
        expect(retry).toHaveAttribute('href', '/forgot-password');
        // Auditoría 375px (30-nov-2026, prod): medía 151,05x19 px en la noticia de enlace inválido.
        expect(retry).toHaveClass('inline-flex', 'min-h-11', 'items-center');
        expect(screen.queryByLabelText('Contraseña nueva')).not.toBeInTheDocument();
    });

    it('un enlace inválido en una ruta explícitamente inglesa conserva el idioma al volver', () => {
        const props = { token: '', linkError: true, navigationLocale: 'en' as const };
        render(<LocaleProvider locale="en"><ResetPasswordForm {...props} /></LocaleProvider>);
        expect(screen.getByRole('link', { name: 'reset password' })).toHaveAttribute('href', '/forgot-password?lang=en');
    });

    it('con linkError tampoco muestra el formulario aunque haya token', () => {
        render(<ResetPasswordForm token="tok123" linkError />);
        expect(screen.getByText(/El enlace no es válido o ha caducado/)).toBeInTheDocument();
        expect(screen.queryByLabelText('Contraseña nueva')).not.toBeInTheDocument();
    });
});

describe('ResetPasswordForm: con token válido', () => {
    beforeEach(() => {
        push.mockReset();
        resetPasswordWithToken.mockReset();
    });
    afterEach(() => vi.useRealTimers());

    it('los campos piden la contraseña nueva dos veces con mínimo 8 caracteres', () => {
        render(<ResetPasswordForm token="tok123" linkError={false} />);
        for (const label of ['Contraseña nueva', 'Repite la contraseña nueva']) {
            const input = screen.getByLabelText(label);
            expect(input).toHaveAttribute('type', 'password');
            expect(input).toHaveAttribute('minLength', '8');
            expect(input).toHaveAttribute('autoComplete', 'new-password');
        }
        expect(screen.getByText('Entre 8 y 128 caracteres.')).toBeInTheDocument();
        expect(screen.getByRole('link', { name: 'Ir a iniciar sesión' })).toHaveAttribute('href', '/sign-in');
    });

    it('envía token y ambas contraseñas a la acción', async () => {
        resetPasswordWithToken.mockResolvedValue({ success: false, message: 'El enlace ha caducado.' });
        render(<ResetPasswordForm token="tok 123" linkError={false} />);
        fillAndSubmit('abcdefgh', 'abcdefgh');
        expect(await screen.findByRole('alert')).toHaveTextContent('El enlace ha caducado.');
        expect(resetPasswordWithToken).toHaveBeenCalledWith({ token: 'tok 123', newPassword: 'abcdefgh', confirmPassword: 'abcdefgh' });
    });

    it('tras guardar con éxito bloquea el formulario y redirige a /sign-in', async () => {
        vi.useFakeTimers();
        resetPasswordWithToken.mockResolvedValue({ success: true, message: 'Contraseña actualizada correctamente.' });
        render(<ResetPasswordForm token="tok123" linkError={false} />);
        fillAndSubmit('abcdefgh', 'abcdefgh');
        await act(async () => {});
        expect(screen.getByRole('status')).toHaveTextContent('Contraseña actualizada correctamente.');
        expect(screen.queryByRole('alert')).not.toBeInTheDocument();
        expect(screen.getByLabelText('Contraseña nueva')).toBeDisabled();
        expect(screen.getByRole('button', { name: 'Contraseña actualizada' })).toBeDisabled();
        expect(push).not.toHaveBeenCalled();
        act(() => { vi.advanceTimersByTime(1300); });
        expect(push).toHaveBeenCalledWith('/sign-in');
    });

    it('un fallo de la acción no redirige y deja el formulario editable', async () => {
        vi.useFakeTimers();
        resetPasswordWithToken.mockResolvedValue({ success: false, message: 'El enlace ha caducado.' });
        render(<ResetPasswordForm token="tok123" linkError={false} />);
        fillAndSubmit('abcdefgh', 'abcdefgh');
        await act(async () => {});
        expect(screen.getByRole('alert')).toHaveTextContent('El enlace ha caducado.');
        expect(screen.getByLabelText('Contraseña nueva')).not.toBeDisabled();
        act(() => { vi.advanceTimersByTime(5000); });
        expect(push).not.toHaveBeenCalled();
    });

    it('una excepción de red muestra el mensaje genérico como alert', async () => {
        resetPasswordWithToken.mockImplementation(async () => { throw new Error('network down'); });
        render(<ResetPasswordForm token="tok123" linkError={false} />);
        fillAndSubmit('abcdefgh', 'abcdefgh');
        expect(await screen.findByRole('alert')).toHaveTextContent('No se pudo guardar la contraseña. Inténtalo de nuevo.');
    });
});
