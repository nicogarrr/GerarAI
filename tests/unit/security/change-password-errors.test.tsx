import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const { changePassword, toastError, toastSuccess } = vi.hoisted(() => ({
    changePassword: vi.fn(),
    toastError: vi.fn(),
    toastSuccess: vi.fn(),
}));
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: vi.fn() }) }));
vi.mock('@/lib/actions/password.actions', () => ({ changePassword }));
vi.mock('sonner', () => ({ toast: { error: toastError, success: toastSuccess } }));

import ChangePassword from '@/components/security/ChangePassword';

function fillAndSubmit() {
    fireEvent.change(screen.getByLabelText('Contraseña actual'), { target: { value: 'vieja-1234' } });
    fireEvent.change(screen.getByLabelText('Contraseña nueva'), { target: { value: 'nueva-12345' } });
    fireEvent.change(screen.getByLabelText('Repite la contraseña nueva'), { target: { value: 'nueva-12345' } });
    fireEvent.submit(screen.getByLabelText('Contraseña actual').closest('form')!);
}

describe('Cambio de contraseña: errores accesibles', () => {
    beforeEach(() => { changePassword.mockReset(); toastError.mockReset(); toastSuccess.mockReset(); });

    it('el error del servidor queda en pantalla como alerta, no solo en un toast', async () => {
        changePassword.mockResolvedValue({ success: false, message: 'La contraseña actual no es correcta.' });
        render(<ChangePassword />);
        fillAndSubmit();
        const alert = await screen.findByRole('alert');
        expect(alert).toHaveTextContent('La contraseña actual no es correcta.');
        expect(toastError).not.toHaveBeenCalled();
    });

    it('si falla la llamada se muestra el aviso de sesión no disponible', async () => {
        changePassword.mockRejectedValue(new Error('boom'));
        render(<ChangePassword />);
        fillAndSubmit();
        expect(await screen.findByRole('alert')).not.toBeEmptyDOMElement();
    });

    it('un reintento limpia el error anterior y el éxito avisa con toast', async () => {
        changePassword.mockResolvedValueOnce({ success: false, message: 'Error previo.' });
        render(<ChangePassword />);
        fillAndSubmit();
        await screen.findByRole('alert');
        changePassword.mockResolvedValueOnce({ success: true, message: 'Hecho.' });
        fillAndSubmit();
        await waitFor(() => expect(screen.queryByRole('alert')).toBeNull());
        expect(toastSuccess).toHaveBeenCalled();
    });

    it('la pista de longitud queda enlazada a la contraseña nueva', () => {
        render(<ChangePassword />);
        const hint = document.getElementById(screen.getByLabelText('Contraseña nueva').getAttribute('aria-describedby')!);
        expect(hint).toHaveTextContent(/8/);
    });
});

// /security monta varios forms a la vez (3-dic-2026, prod 375px): el de 2FA,
// el de cambio de contraseña y el de borrado/exportación convivían sin nombre
// accesible y un lector de pantalla los anunciaba como «formulario»
// indistinguibles (mismo arreglo que #6618 en /settings).

describe('nombre accesible del formulario', () => {
    it('el form de contraseña se anuncia con su nombre', () => {
        render(<ChangePassword />);
        expect(screen.getByRole('form', { name: 'Cambiar contraseña' })).toBeInTheDocument();
    });
});
