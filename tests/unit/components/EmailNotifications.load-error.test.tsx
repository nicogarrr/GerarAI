import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

const { read, save } = vi.hoisted(() => ({ read: vi.fn(), save: vi.fn() }));
vi.mock('@/lib/actions/email-alerts.actions', () => ({
    getEmailAlertStatus: read,
    setEmailAlertPreference: save,
}));
vi.mock('@/lib/alerts/delivery-channels-fetch', () => ({
    fetchDeliveryChannels: async () => ({
        telegramSubs: null,
        emailStatus: await read().catch(() => null),
        pushStatus: null,
    }),
}));
import { LocaleProvider } from '@/lib/i18n/client';
import EmailNotifications from '@/components/alerts/EmailNotifications';

afterEach(() => cleanup());

describe('EmailNotifications: fallo de lectura', () => {
    it('advierte del fallo en vez de dejar el placeholder invisible para siempre', async () => {
        read.mockRejectedValue(new Error('engine down'));
        render(<EmailNotifications />);
        const notice = await screen.findByTestId('email-load-error');
        expect(notice).toHaveTextContent('No se pudo cargar el estado de los avisos por correo');
        // El aviso sale una sola vez (no duplicado en el slot inferior).
        expect(screen.getAllByRole('alert')).toHaveLength(1);
        await waitFor(() => expect(screen.queryByTestId('email-loading-space')).not.toBeInTheDocument());
    });

    it('tras guardar, un refresco fallido conserva el estado y avisa (no desaparece la sección)', async () => {
        save.mockResolvedValue(undefined);
        read.mockResolvedValueOnce({
            smtp: true, email: 'qa@example.com',
            preferences: [{ event_type: 'earnings', enabled: false }],
        });
        render(<EmailNotifications />);
        expect(await screen.findByTestId('email-bound-address')).toBeInTheDocument();
        // El guardado funciona pero el refresco posterior falla.
        read.mockRejectedValueOnce(new Error('engine down'));
        fireEvent.click(screen.getByRole('checkbox'));
        await waitFor(() => expect(save).toHaveBeenCalled());
        // La sección sigue visible con el último estado conocido…
        expect(await screen.findByTestId('email-bound-address')).toBeInTheDocument();
        // …y el fallo se advierte, no se esconde.
        expect(await screen.findByRole('alert')).toHaveTextContent('No se pudo cargar el estado de los avisos por correo');
        expect(screen.queryByTestId('email-loading-space')).not.toBeInTheDocument();
    });

    it.each([
        ['es', 'No se pudo guardar la preferencia de correo. «Reintentar todo» no reintenta el guardado que falló.', 'Volver a consultar el estado', 'Reintentar todo'],
        ['en', 'The email preference could not be saved. “Retry all” does not retry the failed save.', 'Read status again', 'Retry all'],
    ] as const)('separa las frases y cita «Reintentar todo» en vez de un botón propio (%s)', async (locale, notice, oldAction, hintLabel) => {
        read.mockResolvedValueOnce({ smtp: true, email: 'qa@example.com', preferences: [{ event_type: 'earnings', enabled: false }] });
        save.mockRejectedValueOnce(new Error('write failed'));
        render(<LocaleProvider locale={locale}><EmailNotifications /></LocaleProvider>);
        fireEvent.click(await screen.findByRole('checkbox'));
        expect(await screen.findByTestId('email-save-error')).toHaveTextContent(notice);
        // Ya no hay botón propio por canal: la única vía es «Reintentar todo» (arriba).
        expect(screen.queryByRole('button', { name: oldAction })).toBeNull();
        expect(screen.getByText(new RegExp(hintLabel))).toBeInTheDocument();
    });

    it('«Reintentar todo» (refreshSignal) no repite ni borra el guardado fallido', async () => {
        const old = { smtp: true, email: 'qa@example.com', preferences: [{ event_type: 'earnings', enabled: false }] };
        save.mockClear().mockRejectedValueOnce(new Error('write failed'));
        read.mockResolvedValueOnce(old);
        const view = render(<EmailNotifications />);
        fireEvent.click(await screen.findByRole('checkbox'));
        expect(await screen.findByTestId('email-save-error')).toHaveTextContent('no reintenta el guardado que falló');
        let finish!: (status: typeof old) => void;
        read.mockReturnValueOnce(new Promise(resolve => { finish = resolve; }));
        view.rerender(<EmailNotifications refreshSignal={1} />);
        await act(async () => { finish(old); });
        expect(save).toHaveBeenCalledTimes(1);
        expect(screen.getByTestId('email-save-error')).toBeVisible();
        expect(screen.getByRole('checkbox')).not.toBeChecked();
    });

});
