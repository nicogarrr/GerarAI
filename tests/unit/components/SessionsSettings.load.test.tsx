import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const { list } = vi.hoisted(() => ({ list: vi.fn() }));
vi.mock('@/lib/actions/sessions.actions', () => ({
    listAccountSessions: list,
    revokeAccountSession: vi.fn(),
    revokeOtherAccountSessions: vi.fn(),
}));

import SessionsSettings from '@/components/security/SessionsSettings';
import { LocaleProvider } from '@/lib/i18n/client';

beforeEach(() => list.mockReset());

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
});
