import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const { getSession, write } = vi.hoisted(() => ({ getSession: vi.fn(), write: vi.fn() }));
vi.mock('next/headers', () => ({ headers: async () => new Headers(), cookies: async () => ({ get: () => undefined }) }));
vi.mock('@/lib/better-auth/auth', () => ({ getAuth: async () => ({ api: { getSession } }) }));
vi.mock('@/lib/auth/endpoint', () => ({ callAuthEndpoint: write }));

import HorizonForm from '@/components/settings/HorizonForm';
import { updateTradingHorizon } from '@/lib/actions/horizon.actions';
import { AppError } from '@/lib/types/errors';

beforeEach(() => {
    getSession.mockReset().mockResolvedValue({ user: { id: 'fixture-profile' } });
    write.mockReset().mockResolvedValue({});
});

describe('guardado del horizonte', () => {
    it('controla un fallo al leer la sesión sin intentar guardar', async () => {
        getSession.mockRejectedValueOnce(new Error('session fixture unavailable'));
        await expect(updateTradingHorizon('corto')).resolves.toMatchObject({ ok: false, message: expect.stringMatching(/inténtalo/i) });
        expect(write).not.toHaveBeenCalled();
    });

    it('un 500 conserva la elección anterior y permite volver a intentar', async () => {
        write.mockRejectedValueOnce(new AppError('fixture write failure', 'AUTH_ENDPOINT_ERROR', 500));
        render(<HorizonForm initial="largo" />);
        const short = screen.getByRole('button', { name: /corto/i });
        fireEvent.click(short);
        expect(await screen.findByRole('status')).toHaveTextContent('No se pudo completar la operación. Inténtalo de nuevo.');
        expect(short).not.toBeDisabled();
        expect(screen.getByRole('button', { name: /largo/i })).toHaveAttribute('aria-pressed', 'true');
        fireEvent.click(short);
        expect(await screen.findByText(/horizonte guardado/i)).toBeInTheDocument();
        expect(short).toHaveAttribute('aria-pressed', 'true');
        expect(write).toHaveBeenCalledTimes(2);
    });

    it('una opción que no existe sigue sin enviarse al servidor de autenticación', async () => {
        await expect(updateTradingHorizon('inventado')).resolves.toEqual({ ok: false, message: 'Horizonte no válido.' });
        expect(write).not.toHaveBeenCalled();
    });
});
