import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

// Símbolo con formato válido pero inexistente: no hay precio actual que
// evaluar, así que el alta de precio ni se intenta — botón deshabilitado
// con el motivo a la vista, sin «Alerta creada» ni llamada al backend.
vi.mock('next/navigation', () => ({ useSearchParams: () => new URLSearchParams('symbol=ZZZQX&type=price_above&value=250') }));
const createAlertResult = vi.fn(async () => ({ ok: false, cause: 'validation', message: 'Símbolo no reconocido: ZZZQX. Comprueba que exista en bolsa.' }));
vi.mock('@/lib/actions/alerts.actions', () => ({
    createAlert: vi.fn(async () => { throw new Error('An error occurred in the Server Components render.'); }),
    createAlertResult: (...args: unknown[]) => createAlertResult(...(args as [])),
    deleteAlert: vi.fn(),
    getUserAlertsResult: vi.fn(async () => ({ ok: true, alerts: [] })),
    getRecentTriggeredAlerts: vi.fn(async () => []),
    getAlertTickerQuote: vi.fn(async () => null),
}));
vi.mock('@/lib/actions/telegram.actions', () => ({ getTelegramStatus: vi.fn(async () => ({ configured: true })) }));
vi.mock('@/lib/alerts/delivery-channels-fetch', () => import('./alerts-price-channel'));
vi.mock('@/lib/alerts/alerts-overview-fetch', () => ({
    fetchAlertsOverview: async () => {
        const alerts = await import('@/lib/actions/alerts.actions');
        const telegram = await import('@/lib/actions/telegram.actions');
        const [result, telegramStatus, recent] = await Promise.all([
            alerts.getUserAlertsResult(),
            telegram.getTelegramStatus().catch(() => null),
            alerts.getRecentTriggeredAlerts(10).catch(() => []),
        ]);
        return { result, telegramStatus, recent };
    },
}));
vi.mock('@/lib/actions/research.actions', () => ({ reviewResearchExpectations: vi.fn() }));
vi.mock('@/components/search/TickerSearchInput', () => ({ TickerSearchInput: () => <input aria-label="Símbolo" /> }));
const toastError = vi.fn();
const toastSuccess = vi.fn();
vi.mock('sonner', () => ({ toast: { error: (...a: unknown[]) => toastError(...a), success: (...a: unknown[]) => toastSuccess(...a), info: vi.fn() } }));
import AlertsManager from '@/components/alerts/AlertsManager';

describe('alta de alerta con un símbolo que no existe', () => {
    it('sin precio actual no permite crear la alerta de precio', async () => {
        render(<AlertsManager />);
        const crear = await screen.findByRole('button', { name: 'Crear alerta' });
        expect(await screen.findByText('Precio actual: N/D')).toBeInTheDocument();
        await waitFor(() => expect(crear).toBeDisabled());
        expect(screen.getByText(/Sin precio actual no se puede crear una alerta de precio/)).toBeInTheDocument();
        fireEvent.click(crear);
        expect(createAlertResult).not.toHaveBeenCalled();
        expect(toastError).not.toHaveBeenCalled();
        expect(toastSuccess).not.toHaveBeenCalled();
        expect(screen.getByRole('dialog')).toBeInTheDocument();
    });
});
