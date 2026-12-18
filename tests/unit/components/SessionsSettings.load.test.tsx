import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const { list, revoke, revokeOthers } = vi.hoisted(() => ({ list: vi.fn(), revoke: vi.fn(), revokeOthers: vi.fn() }));
vi.mock('@/lib/actions/sessions.actions', () => ({
    listAccountSessions: list,
    revokeAccountSession: revoke,
    revokeOtherAccountSessions: revokeOthers,
}));

import SessionsSettings from '@/components/security/SessionsSettings';
import { LocaleProvider } from '@/lib/i18n/client';

beforeEach(() => {
    list.mockReset();
    revoke.mockReset();
    revokeOthers.mockReset();
});

describe('carga de sesiones', () => {
    it.each(['sesión caducada', 'transporte rechazado'])('permite reintentar tras %s', async (failure) => {
        if (failure === 'sesión caducada') {
            list.mockResolvedValueOnce({ success: false, message: 'fixture', sessions: [] });
        } else {
            list.mockRejectedValueOnce(new Error('transport fixture'));
        }
        list.mockResolvedValueOnce({
            success: true,
            message: '',
            sessions: [{ id: 'fixture', updatedAt: null, expiresAt: null, current: true }],
        });
        render(<LocaleProvider locale="en"><SessionsSettings /></LocaleProvider>);
        expect(screen.getByText('Loading sessions…')).toBeInTheDocument();
        expect(await screen.findByRole('alert')).toHaveTextContent('The action could not be completed. Try again.');
        expect(screen.queryByText('Loading sessions…')).not.toBeInTheDocument();
        expect(screen.queryByText('No active sessions on record.')).not.toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: /retry|try again/i }));
        await waitFor(() => expect(screen.getByText('This session')).toBeInTheDocument());
        expect(screen.queryByRole('alert')).not.toBeInTheDocument();
        expect(list).toHaveBeenCalledTimes(2);
    });

    it.each(['Sign out', 'Sign out other sessions'])('tras %s, solo reintenta leer los dispositivos', async (button) => {
        const current = { id: 'current-fixture', updatedAt: null, expiresAt: null, current: true };
        const other = { ...current, id: 'other-fixture', current: false };
        list.mockResolvedValueOnce({ success: true, message: '', sessions: [current, other] });
        list.mockResolvedValueOnce({ success: true, message: '', sessions: [current] });
        const action = button === 'Sign out' ? revoke : revokeOthers;
        action.mockResolvedValueOnce({ success: true, message: 'fixture', refreshPending: true, sessions: [] });
        render(<LocaleProvider locale="en"><SessionsSettings /></LocaleProvider>);
        fireEvent.click(await screen.findByRole('button', { name: button, exact: true }));
        expect(await screen.findByRole('status')).toHaveTextContent('Sign-out confirmed. The session list could not be refreshed.');
        expect(screen.queryByRole('alert')).not.toBeInTheDocument();
        expect(screen.queryByText('No active sessions on record.')).not.toBeInTheDocument();
        expect(screen.queryByRole('button', { name: 'Sign out' })).not.toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: 'Retry' }));
        expect(await screen.findByText('This session')).toBeInTheDocument();
        expect(screen.queryByRole('status')).not.toBeInTheDocument();
        expect(action).toHaveBeenCalledTimes(1);
        expect(list).toHaveBeenCalledTimes(2);
    });
});
