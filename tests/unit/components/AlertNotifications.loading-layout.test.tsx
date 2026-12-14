import { render, screen, waitFor } from '@testing-library/react';
import { renderToString } from 'react-dom/server';
import { describe, expect, it, vi } from 'vitest';
// Desde #7089 los paneles leen sus estados con UNA GET compartida
// (fetchDeliveryChannels), no con las server actions getPushStatus /
// getEmailAlertStatus: el mock tiene que estar en esa lectura.
const fetchDeliveryChannels = vi.hoisted(() => vi.fn());
vi.mock('@/lib/alerts/delivery-channels-fetch', () => ({ fetchDeliveryChannels }));
vi.mock('@/lib/actions/push.actions', () => ({
    registerPushDevice: vi.fn(), removePushDevice: vi.fn(), setPushPreference: vi.fn(),
}));
vi.mock('@/lib/actions/email-alerts.actions', () => ({ setEmailAlertPreference: vi.fn() }));
import PushNotifications from '@/components/alerts/PushNotifications';
import EmailNotifications from '@/components/alerts/EmailNotifications';

describe('notification panel loading layout', () => {
    it('reserves one text line plus the existing gap in both server-rendered panels', () => {
        const container = document.createElement('div');
        container.innerHTML = renderToString(<><PushNotifications /><EmailNotifications /></>);
        for (const id of ['push-loading-space', 'email-loading-space']) {
            const placeholder = container.querySelector(`[data-testid="${id}"]`);
            expect(placeholder).toHaveClass('h-5');
            // Nada de cajas negras vacías: la espera se lee, no se esconde.
            expect(placeholder).not.toHaveAttribute('aria-hidden');
            expect(placeholder).toHaveAttribute('role', 'status');
            expect(placeholder?.textContent?.trim()).not.toBe('');
            expect(placeholder?.parentElement).toHaveClass('space-y-3');
        }
    });
    it('replaces the email placeholder with the real server-off status', async () => {
        // emailStatus y pushStatus DISTINTOS a propósito: si el panel de correo
        // leyera pushStatus (activado, con otra forma) no saldría "servidor sin correo".
        fetchDeliveryChannels.mockResolvedValue({
            telegramSubs: [],
            emailStatus: { smtp: false, email: null, preferences: [] },
            pushStatus: { enabled: true, public_key: 'pk', preferences: [] },
        });
        render(<EmailNotifications />);
        expect(screen.getByTestId('email-loading-space')).toBeInTheDocument();
        expect(await screen.findByTestId('email-server-off')).toBeVisible();
        await waitFor(() => expect(screen.queryByTestId('email-loading-space')).not.toBeInTheDocument());
        expect(fetchDeliveryChannels).toHaveBeenCalled();
    });
    it('shows the bound address from emailStatus, not from pushStatus', async () => {
        fetchDeliveryChannels.mockResolvedValue({
            telegramSubs: [],
            emailStatus: { smtp: true, email: 'nico@example.com', preferences: [] },
            pushStatus: null,
        });
        render(<EmailNotifications />);
        expect(await screen.findByTestId('email-bound-address')).toHaveTextContent('nico@example.com');
        expect(screen.queryByTestId('email-server-off')).not.toBeInTheDocument();
        expect(screen.queryByTestId('email-load-error')).not.toBeInTheDocument();
    });
    it('if the shared read fails, the email panel warns instead of staying blank', async () => {
        fetchDeliveryChannels.mockRejectedValue(new Error('delivery channels http 500'));
        render(<EmailNotifications />);
        expect(await screen.findByTestId('email-load-error')).toBeVisible();
        expect(screen.queryByTestId('email-loading-space')).not.toBeInTheDocument();
        expect(screen.queryByTestId('email-server-off')).not.toBeInTheDocument();
    });
});
