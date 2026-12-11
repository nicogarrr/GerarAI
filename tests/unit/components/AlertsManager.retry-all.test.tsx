import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const params = vi.hoisted(() => ({ value: '' }));
const telegram = vi.hoisted(() => ({ configured: true }));
const readTelegram = vi.hoisted(() => vi.fn());
const delivery = vi.hoisted((): DeliveryChannelsData => ({ telegramSubs: [], emailStatus: null, pushStatus: null }));

vi.mock('next/navigation', () => ({ useSearchParams: () => new URLSearchParams(params.value) }));
vi.mock('@/lib/actions/alerts.actions', () => ({
    createAlertResult: vi.fn(), deleteAlert: vi.fn(),
    getUserAlertsResult: vi.fn(async () => ({ ok: true, alerts: [] })),
    getRecentTriggeredAlerts: vi.fn(async () => []),
}));
vi.mock('@/lib/actions/telegram.actions', () => ({
    getTelegramStatus: readTelegram,
}));
vi.mock('@/lib/alerts/alerts-overview-fetch', () => ({
    fetchAlertsOverview: async () => {
        const alerts = await import('@/lib/actions/alerts.actions');
        const t = await import('@/lib/actions/telegram.actions');
        const [result, telegramStatus, recent] = await Promise.all([
            alerts.getUserAlertsResult(),
            t.getTelegramStatus().catch(() => null),
            alerts.getRecentTriggeredAlerts(10).catch(() => []),
        ]);
        return { result, telegramStatus, recent };
    },
}));
vi.mock('@/lib/alerts/delivery-channels-fetch', () => ({
    fetchDeliveryChannels: vi.fn(async () => ({ ...delivery })),
}));
vi.mock('@/lib/actions/research.actions', () => ({ reviewResearchExpectations: vi.fn() }));
vi.mock('@/components/search/TickerSearchInput', () => ({ TickerSearchInput: () => <input aria-label="Símbolo" /> }));
import AlertsManager from '@/components/alerts/AlertsManager';
import { getUserAlertsResult } from '@/lib/actions/alerts.actions';
import { fetchDeliveryChannels, type DeliveryChannelsData } from '@/lib/alerts/delivery-channels-fetch';

describe('alerts: un solo «Reintentar todo» por estado de fallo', () => {
    beforeEach(() => {
        params.value = '';
        readTelegram.mockReset().mockImplementation(async () => telegram);
        vi.mocked(fetchDeliveryChannels).mockReset().mockImplementation(async () => ({ ...delivery }));
        vi.mocked(getUserAlertsResult).mockReset().mockImplementation(async () => ({ ok: true, alerts: [] }));
    });

    it('si solo fallan los canales, el encabezado muestra un único «Reintentar todo» que vuelve a consultarlos', async () => {
        vi.mocked(fetchDeliveryChannels).mockRejectedValueOnce(new Error('offline'));
        render(<AlertsManager />);
        const retryAll = await screen.findByRole('button', { name: 'Reintentar todo' });
        expect(screen.getAllByRole('button', { name: /Reintentar/ })).toHaveLength(1);
        fireEvent.click(retryAll);
        await waitFor(() => expect(fetchDeliveryChannels).toHaveBeenCalledTimes(2));
        await waitFor(() => expect(screen.queryByRole('button', { name: 'Reintentar todo' })).not.toBeInTheDocument());
        expect(getUserAlertsResult).toHaveBeenCalledTimes(2);
    });

    it('si fallan alertas y canales, solo queda el «Reintentar todo» del error y el del encabezado no se pinta', async () => {
        vi.mocked(fetchDeliveryChannels).mockRejectedValueOnce(new Error('offline'));
        vi.mocked(getUserAlertsResult)
            .mockResolvedValueOnce({ ok: false, cause: 'offline' } as never)
            .mockResolvedValue({ ok: true, alerts: [] } as never);
        render(<AlertsManager />);
        const retryAll = await screen.findByRole('button', { name: 'Reintentar todo' });
        expect(screen.getAllByRole('button', { name: /Reintentar/ })).toHaveLength(1);
        fireEvent.click(retryAll);
        await waitFor(() => expect(fetchDeliveryChannels).toHaveBeenCalledTimes(2));
        await waitFor(() => expect(screen.queryByRole('button', { name: 'Reintentar todo' })).not.toBeInTheDocument());
        expect(getUserAlertsResult).toHaveBeenCalledTimes(2);
    });
});
