import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

// Auditoría de flujo r5 (11-nov): un alta nueva queda pendiente de
// aprobación. La pantalla de estado sustituía al formulario pero la URL
// seguía en /sign-up: al recargar (o al volver a la pestaña más tarde)
// reaparecía el formulario vacío, sin rastro de que el alta había ido bien.

const push = vi.fn();
vi.mock('next/navigation', () => ({ useRouter: () => ({ push, refresh: vi.fn() }) }));
const signUpWithEmail = vi.fn();
vi.mock('@/lib/actions/auth.actions', () => ({ signUpWithEmail: (...a: unknown[]) => signUpWithEmail(...a) }));
vi.mock('@/components/forms/AccessRequestForm', () => ({ default: () => <form aria-label="Pedir acceso a GerarAI" /> }));
const toastError = vi.fn();
vi.mock('sonner', () => ({ toast: { error: (...a: unknown[]) => toastError(...a) } }));

import SignUpForm from '@/components/forms/SignUpForm';

async function submitValidForm() {
    render(<SignUpForm signUpOpen />);
    fireEvent.change(screen.getByLabelText('Nombre completo'), { target: { value: 'Nico Pruebas' } });
    fireEvent.change(screen.getByLabelText('Nombre de usuario'), { target: { value: 'nico_pruebas' } });
    fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'nico@example.com' } });
    fireEvent.change(screen.getByLabelText('Contraseña'), { target: { value: 'super-secreta-1' } });
    fireEvent.click(screen.getByRole('checkbox'));
    fireEvent.click(screen.getByRole('button', { name: 'Crear cuenta' }));
}

describe('Alta pendiente de aprobación: estado visible y estable', () => {
    let replaceState: ReturnType<typeof vi.spyOn>;
    beforeEach(() => {
        vi.clearAllMocks();
        replaceState = vi.spyOn(window.history, 'replaceState').mockImplementation(() => {});
    });
    afterEach(() => replaceState.mockRestore());

    it('pendiente: enseña la pantalla de cuenta pendiente y la URL pasa a /cuenta-pendiente', async () => {
        signUpWithEmail.mockResolvedValue({ success: true, accountStatus: 'pending' });
        await submitValidForm();
        expect(await screen.findByRole('heading', { name: 'Cuenta creada. Pendiente de aprobación' })).toBeInTheDocument();
        expect(screen.getByText(/te avisaremos por email/i)).toBeInTheDocument();
        expect(replaceState).toHaveBeenCalledWith(null, '', '/cuenta-pendiente?estado=pendiente');
        expect(push).not.toHaveBeenCalled();
    });

    it('sin accountStatus en la respuesta también es pendiente (con aprobación no hay sesión)', async () => {
        signUpWithEmail.mockResolvedValue({ success: true });
        await submitValidForm();
        await waitFor(() => expect(replaceState).toHaveBeenCalledWith(null, '', '/cuenta-pendiente?estado=pendiente'));
    });

    it('error del servidor: toast con el motivo y sin pantalla de estado', async () => {
        signUpWithEmail.mockResolvedValue({ success: false, error: 'Email ya registrado' });
        await submitValidForm();
        await waitFor(() => expect(toastError).toHaveBeenCalledWith(expect.any(String), { description: 'Email ya registrado' }));
        expect(replaceState).not.toHaveBeenCalled();
        expect(push).not.toHaveBeenCalled();
    });

    it('error del servidor sin motivo: descripción genérica', async () => {
        signUpWithEmail.mockResolvedValue({ success: false });
        await submitValidForm();
        await waitFor(() => expect(toastError).toHaveBeenCalledWith(expect.any(String), { description: expect.any(String) }));
    });

    it('la acción lanza Error: el toast muestra su mensaje', async () => {
        signUpWithEmail.mockRejectedValue(new Error('boom de red'));
        await submitValidForm();
        await waitFor(() => expect(toastError).toHaveBeenCalledWith(expect.any(String), { description: 'boom de red' }));
    });

    it('la acción lanza algo que no es Error: mensaje inesperado genérico', async () => {
        signUpWithEmail.mockRejectedValue('fallo opaco');
        await submitValidForm();
        await waitFor(() => expect(toastError).toHaveBeenCalledWith(expect.any(String), { description: expect.any(String) }));
    });

    it('aprobada: entra directo a /inicio sin tocar la URL a mano', async () => {
        signUpWithEmail.mockResolvedValue({ success: true, accountStatus: 'approved' });
        await submitValidForm();
        await waitFor(() => expect(push).toHaveBeenCalledWith('/inicio'));
        expect(replaceState).not.toHaveBeenCalled();
    });
});
