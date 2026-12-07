import { render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
vi.mock('next/navigation', () => ({ useSearchParams: () => new URLSearchParams('symbol=MSFT&type=price_change&value=5') }));
vi.mock('@/lib/actions/alerts.actions', () => ({
    createAlert: vi.fn(), createAlertResult: vi.fn(async () => ({ ok: true, alert: {} })), deleteAlert: vi.fn(),
    getUserAlertsResult: vi.fn(async () => ({ ok: true, alerts: [] })),
    getRecentTriggeredAlerts: vi.fn(async () => []),
}));
vi.mock('@/lib/actions/telegram.actions', () => ({ getTelegramStatus: vi.fn(async () => null) }));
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
import AlertsManager from '@/components/alerts/AlertsManager';

describe('Alert creation selector labels', () => {
    it('exposes the alert type selector by its visible label', async () => {
        render(<AlertsManager />);
        await waitFor(() => expect(screen.getByRole('combobox', { name: 'Tipo de alerta' })).toBeInTheDocument());
        expect(screen.getByRole('combobox', { name: 'Tipo de alerta' })).toHaveAttribute('id', 'type');
    });
    it('exposes the operator selector by its visible label for percentage alerts', async () => {
        render(<AlertsManager />);
        await waitFor(() => expect(screen.getByRole('combobox', { name: 'Operador' })).toBeInTheDocument());
        expect(screen.getByRole('combobox', { name: 'Operador' })).toHaveAttribute('id', 'operator');
    });
});
