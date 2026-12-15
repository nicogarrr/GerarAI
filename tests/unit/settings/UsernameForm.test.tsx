import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { LocaleProvider } from '@/lib/i18n/client';
import UsernameForm from '@/components/settings/UsernameForm';

const { updateUsername, checkUsernameAvailability, refresh } = vi.hoisted(() => ({
    updateUsername: vi.fn(), checkUsernameAvailability: vi.fn(), refresh: vi.fn(),
}));
vi.mock('@/lib/actions/username.actions', () => ({ updateUsername, checkUsernameAvailability }));
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh }) }));

const show = (initial: string | null = 'viejo_nombre') =>
    render(<LocaleProvider locale="es"><UsernameForm initial={initial} /></LocaleProvider>);

const input = () => screen.getByLabelText('Nombre de usuario');
const save = () => screen.getByTestId('username-save');

beforeEach(() => {
    vi.clearAllMocks();
    updateUsername.mockResolvedValue({ ok: true, username: 'nuevo_nombre' });
    checkUsernameAvailability.mockResolvedValue('free');
});

describe('Ajustes > Nombre de usuario', () => {
    it('muestra el nombre actual y deshabilita guardar sin cambios', () => {
        show();
        expect(screen.getByTestId('username-current')).toHaveTextContent('viejo_nombre');
        expect(save()).toBeDisabled();
    });

    it('cuenta antigua sin nombre: aviso y guardar habilitado al escribir', async () => {
        show(null);
        expect(screen.getByTestId('username-missing')).toBeInTheDocument();
        fireEvent.change(input(), { target: { value: 'primer_nombre' } });
        expect(save()).toBeEnabled();
        expect(await screen.findByText('Está libre.')).toBeInTheDocument();
        expect(checkUsernameAvailability).toHaveBeenCalledWith('primer_nombre');
        expect(updateUsername).not.toHaveBeenCalled();
    });

    it('mismo nombre con otras mayúsculas: guardar deshabilitado', () => {
        show('viejo_nombre');
        fireEvent.change(input(), { target: { value: 'VIEJO_NOMBRE' } });
        expect(save()).toBeDisabled();
    });

    it('nombre inválido: error local sin llamar a la acción', async () => {
        show();
        fireEvent.change(input(), { target: { value: 'con espacios' } });
        fireEvent.click(save());
        expect(updateUsername).not.toHaveBeenCalled();
        expect(await screen.findByRole('alert')).toHaveTextContent(/3 a 20 caracteres/);
    });

    it('cambio válido: llama a la acción con el valor y confirma', async () => {
        show();
        fireEvent.change(input(), { target: { value: 'nuevo_nombre' } });
        fireEvent.click(save());
        await waitFor(() => expect(updateUsername).toHaveBeenCalledWith('nuevo_nombre'));
        expect(await screen.findByTestId('username-message')).toHaveTextContent('Nombre guardado.');
        expect(screen.getByTestId('username-current')).toHaveTextContent('nuevo_nombre');
        expect(save()).toBeDisabled();
        // Sin refresh, Comunidad/perfil (render en servidor) seguirían
        // viendo «sin username» y bloqueando publicar hasta recargar.
        expect(refresh).toHaveBeenCalledTimes(1);
    });

    it('error de la acción (en uso): se muestra su mensaje y se conserva el nombre actual', async () => {
        updateUsername.mockResolvedValue({ ok: false, message: 'Ese nombre de usuario ya está en uso. Prueba con otro.' });
        show();
        fireEvent.change(input(), { target: { value: 'nombre_ocupado' } });
        fireEvent.click(save());
        expect(await screen.findByRole('alert')).toHaveTextContent('ya está en uso');
        expect(screen.getByTestId('username-current')).toHaveTextContent('viejo_nombre');
    });
});
