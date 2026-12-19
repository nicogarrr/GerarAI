import React from 'react';
import { act, fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const { requestPasswordReset } = vi.hoisted(() => ({ requestPasswordReset: vi.fn() }));
vi.mock('@/lib/actions/password.actions', () => ({ requestPasswordReset }));

import ForgotPasswordForm from '@/components/auth/ForgotPasswordForm';
import { LocaleProvider } from '@/lib/i18n/client';

const fillEmailAndSubmit = (email: string) => {
    fireEvent.change(screen.getByLabelText('Email de la cuenta'), { target: { value: email } });
    const button = screen.getByRole('button', { name: /Enviar enlace de restablecimiento|Enviando…/ });
    fireEvent.submit(button.closest('form') as HTMLFormElement);
    return button;
};

describe('ForgotPasswordForm: sin SMTP configurado', () => {
    it('no muestra el formulario y ofrece Seguridad y el email de soporte', () => {
        render(<ForgotPasswordForm emailConfigured={false} supportEmail="soporte@gerar.ai" />);
        expect(screen.getByText(/El restablecimiento por correo no está disponible/)).toBeInTheDocument();
        expect(screen.getByRole('link', { name: 'Seguridad' })).toHaveAttribute('href', '/security');
        expect(screen.getByRole('link', { name: 'soporte@gerar.ai' })).toHaveAttribute('href', 'mailto:soporte@gerar.ai');
        expect(screen.queryByLabelText('Email de la cuenta')).not.toBeInTheDocument();
    });

    it('sin email de soporte apunta al centro de ayuda', () => {
        render(<ForgotPasswordForm emailConfigured={false} supportEmail="" />);
        expect(screen.getByRole('link', { name: 'centro de ayuda' })).toHaveAttribute('href', '/help');
        expect(screen.queryByRole('link', { name: /mailto:/ })).not.toBeInTheDocument();
    });
});

describe('ForgotPasswordForm: con SMTP configurado', () => {
    beforeEach(() => { requestPasswordReset.mockReset(); });

    it('pide el email de la cuenta con su etiqueta asociada', () => {
        render(<ForgotPasswordForm emailConfigured supportEmail="" />);
        const input = screen.getByLabelText('Email de la cuenta');
        expect(input).toHaveAttribute('type', 'email');
        expect(input).toHaveAttribute('required');
        expect(input).toHaveAttribute('autoComplete', 'email');
        const back = screen.getByRole('link', { name: 'Volver a iniciar sesión' });
        expect(back).toHaveAttribute('href', '/sign-in');
        // Auditoría 375px (30-nov-2026, prod): el enlace de regreso medía
        // 136,64x19 px. Caja atómica de 44 px (el pie ya es línea propia).
        expect(back).toHaveClass('inline-flex', 'min-h-11', 'items-center');
    });

    it('submit vacío muestra «El email es obligatorio» (ES) como alert, no llama a la acción y enfoca el campo', async () => {
        // Medido en prod a 375px (3-dic-2026): el submit vacío mostraba la
        // bubble NATIVA del navegador («Please fill out this field.», en el
        // idioma del navegador, no de la app). La convención del repo (ver
        // InputField) es mostrar solo mensajes ES; de ahí noValidate + la
        // validación en cliente de abajo.
        render(<ForgotPasswordForm emailConfigured supportEmail="" />);
        const button = screen.getByRole('button', { name: 'Enviar enlace de restablecimiento' });
        const form = button.closest('form') as HTMLFormElement;
        expect(form).toHaveAttribute('noValidate');
        fireEvent.submit(form);
        expect(await screen.findByRole('alert')).toHaveTextContent('El email es obligatorio');
        expect(requestPasswordReset).not.toHaveBeenCalled();
        expect(document.activeElement).toBe(screen.getByLabelText('Email de la cuenta'));
        // Pin del marcado de error en el campo (auditor 1, #6613): mata los
        // mutantes «sin aria-invalid» y «aria-invalid siempre».
        const input = screen.getByLabelText('Email de la cuenta');
        expect(input).toHaveAttribute('aria-invalid', 'true');
        expect(input).toHaveAttribute('aria-describedby', 'forgot-result');
    });

    it('email con formato inválido muestra «Introduce un email válido» (ES) y no llama a la acción', async () => {
        render(<ForgotPasswordForm emailConfigured supportEmail="" />);
        fillEmailAndSubmit('no-es-un-email');
        expect(await screen.findByRole('alert')).toHaveTextContent('Introduce un email válido');
        expect(requestPasswordReset).not.toHaveBeenCalled();
        expect(document.activeElement).toBe(screen.getByLabelText('Email de la cuenta'));
        const input = screen.getByLabelText('Email de la cuenta');
        expect(input).toHaveAttribute('aria-invalid', 'true');
        expect(input).toHaveAttribute('aria-describedby', 'forgot-result');
    });

    it('EN conserva el idioma al volver y valida correo vacío/inválido sin enviar', async () => {
        const props = { emailConfigured: true, supportEmail: '', navigationLocale: 'en' as const };
        render(<LocaleProvider locale="en"><ForgotPasswordForm {...props} /></LocaleProvider>);
        expect(screen.getByRole('link', { name: 'Back to sign in' })).toHaveAttribute('href', '/sign-in?lang=en');
        const input = screen.getByLabelText('Account email');
        const form = screen.getByRole('button', { name: 'Send reset link' }).closest('form')!;
        fireEvent.submit(form);
        expect(await screen.findByRole('alert')).toHaveTextContent('Enter your email.');
        fireEvent.change(input, { target: { value: 'fixture-invalid' } });
        fireEvent.submit(form);
        expect(await screen.findByRole('alert')).toHaveTextContent('Enter a valid email address.');
        expect(input).toHaveFocus();
        expect(requestPasswordReset).not.toHaveBeenCalled();
    });

    it('envía el email a la acción y muestra el mensaje como status, no alert', async () => {
        // La normalización (trim + minúsculas) la hace la acción en el servidor;
        // aquí importa que el componente la llame y muestre su mensaje.
        requestPasswordReset.mockResolvedValue({ kind: 'neutral', message: 'Si tienes una cuenta, comprueba si ha llegado un enlace.' });
        render(<ForgotPasswordForm emailConfigured supportEmail="" />);
        fillEmailAndSubmit('nico@ejemplo.com');
        expect(await screen.findByRole('status')).toHaveTextContent('Si tienes una cuenta, comprueba si ha llegado un enlace.');
        expect(screen.queryByRole('alert')).not.toBeInTheDocument();
        // Con un resultado neutro el campo no queda marcado como inválido.
        expect(screen.getByLabelText('Email de la cuenta')).not.toHaveAttribute('aria-invalid');
        expect(requestPasswordReset).toHaveBeenCalledWith('nico@ejemplo.com');
        expect(screen.getByRole('button', { name: 'Enviar enlace de restablecimiento' })).not.toBeDisabled();
    });

    it('deshabilita el botón mientras la solicitud está en vuelo', async () => {
        let resolveRequest: (value: { kind: 'neutral' | 'error'; message: string }) => void = () => {};
        requestPasswordReset.mockImplementation(() => new Promise((resolve) => { resolveRequest = resolve; }));
        render(<ForgotPasswordForm emailConfigured supportEmail="" />);
        const button = fillEmailAndSubmit('nico@ejemplo.com');
        expect(button).toBeDisabled();
        expect(button).toHaveTextContent('Enviando…');
        await act(async () => {
            resolveRequest({ kind: 'neutral', message: 'listo' });
        });
        expect(screen.getByRole('status')).toHaveTextContent('listo');
        expect(screen.getByRole('button', { name: 'Enviar enlace de restablecimiento' })).not.toBeDisabled();
    });

    it('un rechazo de la acción se muestra como alert con el mensaje del servidor', async () => {
        requestPasswordReset.mockResolvedValue({ kind: 'error', message: 'El restablecimiento por correo no está configurado en este despliegue.' });
        render(<ForgotPasswordForm emailConfigured supportEmail="" />);
        fillEmailAndSubmit('nico@ejemplo.com');
        expect(await screen.findByRole('alert')).toHaveTextContent('no está configurado en este despliegue');
        expect(screen.queryByRole('status')).not.toBeInTheDocument();
    });

    it('una excepción de red muestra el mensaje genérico como alert y reactiva el botón', async () => {
        requestPasswordReset.mockImplementation(async () => { throw new Error('network down'); });
        render(<ForgotPasswordForm emailConfigured supportEmail="" />);
        fillEmailAndSubmit('nico@ejemplo.com');
        expect(await screen.findByRole('alert')).toHaveTextContent('No se pudo procesar la solicitud. Inténtalo de nuevo en unos minutos.');
        expect(screen.getByRole('button', { name: 'Enviar enlace de restablecimiento' })).not.toBeDisabled();
    });
});
