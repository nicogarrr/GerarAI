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
    fireEvent.click(screen.getByRole('button', { name: 'Solicitar acceso' }));
}

describe('Alta pendiente de aprobación: estado visible y estable', () => {
    let replaceState: ReturnType<typeof vi.spyOn>;
    beforeEach(() => {
        vi.clearAllMocks();
        replaceState = vi.spyOn(window.history, 'replaceState').mockImplementation(() => {});
    });
    afterEach(() => replaceState.mockRestore());

    it.each([true, false])('muestra un único aviso de espera con alta abierta=%s', (signUpOpen) => {
        render(<SignUpForm signUpOpen={signUpOpen} />);
        // La revisión por tandas describe la solicitud con el registro cerrado.
        // En alta abierta, la aprobación sigue siendo manual y sin plazo.
        const approval = signUpOpen
            ? /manual.*no hay un plazo garantizado/i
            : /manual.*por tandas.*sin plazo garantizado/i;
        expect(screen.getAllByText(approval)).toHaveLength(1);
        expect(screen.getAllByText(/avisaremos por email|avisamos por email/i)).toHaveLength(1);
        if (signUpOpen) expect(screen.getByRole('button', { name: 'Solicitar acceso' })).toBeInTheDocument();
        else expect(screen.getByRole('form', { name: 'Pedir acceso a GerarAI' })).toBeInTheDocument();
    });

    it('pendiente: enseña la pantalla de cuenta pendiente y la URL pasa a /cuenta-pendiente', async () => {
        signUpWithEmail.mockResolvedValue({ success: true, accountStatus: 'pending' });
        await submitValidForm();
        expect(await screen.findByRole('heading', { name: 'Solicitud recibida' })).toBeInTheDocument();
        expect(screen.getByText(/te avisaremos por email/i)).toBeInTheDocument();
        // Neutra: no afirma que la cuenta se haya creado (un email ya registrado ve lo mismo).
        expect(screen.queryByText(/cuenta creada/i)).not.toBeInTheDocument();
        expect(screen.getByText(/si ya ten[ií]as una cuenta con ese email, no se ha creado otra/i)).toBeInTheDocument();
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
        const alert = await screen.findByRole('alert');
        expect(alert).toHaveTextContent('Email ya registrado');
        expect(alert).toHaveTextContent('No se pudo crear la cuenta');
        expect(alert).toHaveFocus();
        expect(toastError).not.toHaveBeenCalled();
        expect(replaceState).not.toHaveBeenCalled();
        expect(push).not.toHaveBeenCalled();
    });

    it('error del servidor sin motivo: descripción genérica', async () => {
        signUpWithEmail.mockResolvedValue({ success: false });
        await submitValidForm();
        const alert = await screen.findByRole('alert');
        expect(alert).toHaveTextContent('No hemos podido crear tu cuenta.');
        expect(alert).toHaveTextContent('No se pudo crear la cuenta');
        expect(alert).toHaveFocus();
    });

    it('la acción lanza Error: el toast muestra su mensaje', async () => {
        signUpWithEmail.mockRejectedValue(new Error('boom de red'));
        await submitValidForm();
        const alert = await screen.findByRole('alert');
        expect(alert).toHaveTextContent('boom de red');
        expect(alert).toHaveFocus();
    });

    it('la acción lanza algo que no es Error: mensaje inesperado genérico', async () => {
        signUpWithEmail.mockRejectedValue('fallo opaco');
        await submitValidForm();
        const alert = await screen.findByRole('alert');
        expect(alert).toHaveTextContent('Ha ocurrido un error inesperado. Inténtalo de nuevo.');
        expect(alert).toHaveTextContent('No se pudo crear la cuenta');
        expect(alert).toHaveFocus();
    });

    it('un reintento correcto quita la alerta del fallo anterior', async () => {
        signUpWithEmail.mockResolvedValueOnce({ success: false, error: 'Email ya registrado' });
        await submitValidForm();
        await screen.findByRole('alert');
        signUpWithEmail.mockResolvedValueOnce({ success: true, accountStatus: 'pending' });
        fireEvent.click(screen.getByRole('button', { name: 'Solicitar acceso' }));
        await screen.findByRole('heading', { name: 'Solicitud recibida' });
        expect(screen.queryByRole('alert')).toBeNull();
    });

    it('el progreso de un reintento tras un fallo no deja la alerta vieja', async () => {
        signUpWithEmail.mockResolvedValueOnce({ success: false, error: 'Email ya registrado' });
        await submitValidForm();
        await screen.findByRole('alert');
        signUpWithEmail.mockReturnValueOnce(new Promise(() => {}));
        fireEvent.click(screen.getByRole('button', { name: 'Solicitar acceso' }));
        await waitFor(() => expect(signUpWithEmail).toHaveBeenCalledTimes(2));
        expect(screen.queryByText('Email ya registrado')).toBeNull();
    });

    it('aprobada: entra directo a /inicio sin tocar la URL a mano', async () => {
        signUpWithEmail.mockResolvedValue({ success: true, accountStatus: 'approved' });
        await submitValidForm();
        await waitFor(() => expect(push).toHaveBeenCalledWith('/inicio'));
        expect(replaceState).not.toHaveBeenCalled();
    });
});
