import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const { changePassword, setPassword, refresh, toastSuccess, toastError } = vi.hoisted(() => ({
    changePassword: vi.fn(),
    setPassword: vi.fn(),
    refresh: vi.fn(),
    toastSuccess: vi.fn(),
    toastError: vi.fn(),
}));
vi.mock('@/lib/actions/password.actions', () => ({ changePassword, setPassword }));
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh }) }));
vi.mock('@/lib/lazy-toast', () => ({ lazyToast: { success: toastSuccess, error: toastError } }));

import ChangePassword from '@/components/security/ChangePassword';

function fillAndSubmit(hasPassword: boolean) {
    if (hasPassword) fireEvent.change(screen.getByLabelText('Contraseña actual'), { target: { value: 'vieja-1234' } });
    fireEvent.change(screen.getByLabelText('Contraseña nueva'), { target: { value: 'nueva-12345' } });
    fireEvent.change(screen.getByLabelText('Repite la contraseña nueva'), { target: { value: 'nueva-12345' } });
    fireEvent.submit(screen.getByRole('button', { name: /contraseña/i }).closest('form')!);
}

describe('Contraseña creada o cambiada: el servidor se relee para destapar 2FA', () => {
    beforeEach(() => { for (const fn of [changePassword, setPassword, refresh, toastSuccess, toastError]) fn.mockReset(); });

    it('cuenta OAuth (sin contraseña): setPassword con éxito refresca la página de seguridad', async () => {
        setPassword.mockResolvedValue({ success: true, message: 'Contraseña creada.' });
        render(<ChangePassword hasPassword={false} />);
        fillAndSubmit(false);
        await waitFor(() => expect(toastSuccess).toHaveBeenCalled());
        expect(setPassword).toHaveBeenCalledWith({ newPassword: 'nueva-12345', confirmPassword: 'nueva-12345' });
        expect(changePassword).not.toHaveBeenCalled();
        expect(refresh).toHaveBeenCalledTimes(1);
    });

    it('cambio con contraseña actual: también refresca y no llama a setPassword', async () => {
        changePassword.mockResolvedValue({ success: true, message: 'Contraseña actualizada.' });
        render(<ChangePassword hasPassword />);
        fillAndSubmit(true);
        await waitFor(() => expect(toastSuccess).toHaveBeenCalled());
        expect(changePassword).toHaveBeenCalled();
        expect(setPassword).not.toHaveBeenCalled();
        expect(refresh).toHaveBeenCalledTimes(1);
    });

    it('fallo del servidor: no hay refresh (hasPassword sigue siendo cierto)', async () => {
        setPassword.mockResolvedValue({ success: false, message: 'No se pudo crear.' });
        render(<ChangePassword hasPassword={false} />);
        fillAndSubmit(false);
        expect(await screen.findByRole('alert')).toHaveTextContent('No se pudo crear.');
        expect(refresh).not.toHaveBeenCalled();
    });
});
