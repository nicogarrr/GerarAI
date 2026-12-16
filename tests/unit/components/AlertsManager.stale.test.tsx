import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { useEffect } from 'react';
import { PrivateViewCacheScope, usePrivateViewCache } from '@/components/PrivateViewCacheScope';
import { writeCachedAlertsOverview } from '@/lib/alerts/alerts-cache';
import AlertsManager from '@/components/alerts/AlertsManager';
import type { Alert, TriggeredAlertDelivery } from '@/lib/actions/alerts.actions';

const mocks = vi.hoisted(() => ({ overview: vi.fn(), mutate: vi.fn(), channels: vi.fn() }));
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: vi.fn() }), useSearchParams: () => new URLSearchParams('symbol=AAPL&type=price_below&value=120') }));
vi.mock('@/lib/actions/alerts.actions', () => ({
    createAlertResult: mocks.mutate, setAlertSnooze: mocks.mutate, updateAlert: mocks.mutate,
    deleteAlert: mocks.mutate, actOnTriggeredAlert: mocks.mutate, getAlertBacklogSummary: vi.fn(async () => null),
}));
vi.mock('@/lib/alerts/alerts-overview-fetch', () => ({ fetchAlertsOverview: mocks.overview }));
vi.mock('@/lib/alerts/delivery-channels-fetch', () => ({ fetchDeliveryChannels: mocks.channels }));
vi.mock('@/components/search/TickerSearchInput', () => ({ TickerSearchInput: () => <input aria-label="Símbolo" /> }));
const userId = 'test-user-A';
const item: Alert = { _id: '1', symbol: 'AAPL', type: 'price_below', condition: { operator: '<', value: 120 }, isActive: true, createdAt: '2026-12-01T00:00:00Z', updatedAt: '2026-12-01T00:00:00Z', channels: ['in_app'], triggerCount: 1 };
const other: Alert = { ...item, _id: '2', symbol: 'MSFT' };
const recent: TriggeredAlertDelivery = { id: 1, title: 'Cached synthetic alert', message: '', severity: 'info', status: 'active', alert_type: 'price_below', channels: [], deliveries: {}, ticker: 'AAPL', triggeredAt: null, sourceUrl: null, companyName: null, eventDate: null, eventDateSource: null, eventForm: null, createdAt: item.createdAt };
const saved = { alerts: [item, other], recent: [recent], fetchedAt: '2026-12-01T00:00:00Z' };
function Seed() {
    const scope = usePrivateViewCache();
    useEffect(() => { writeCachedAlertsOverview(scope, userId, saved); }, [scope]);
    return null;
}

it('keeps cached filters and expansion, blocks every mutation and resumes only after a fresh result', async () => {
    // Tener un permiso no demuestra que las reglas guardadas sigan vigentes.
    mocks.channels.mockResolvedValue({
        telegramSubs: null,
        emailStatus: { email: 'user@example.invalid', smtp: true, preferences: [{ event_type: 'price_alert', enabled: true }] },
        pushStatus: null,
    });
    mocks.overview.mockResolvedValueOnce({ result: { ok: false, cause: 'offline' }, telegramStatus: null, recent: [] });
    let finish!: (value: unknown) => void;
    mocks.overview.mockReturnValueOnce(new Promise((resolve) => { finish = resolve; }));
    render(<PrivateViewCacheScope userId={userId}>
        <Seed />
        <AlertsManager userId={userId} deliveryChannels={<button>Test delivery preferences</button>} />
    </PrivateViewCacheScope>);
    expect(await screen.findByText(/guardadas son de solo lectura/)).toBeVisible();
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(screen.queryByTestId('alerts-channels-once')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Nueva alerta' })).toBeDisabled();
    expect(screen.queryByRole('button', { name: 'Test delivery preferences' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Más acciones|Descartar|Reconocer/ })).not.toBeInTheDocument();
    expect(screen.getAllByTestId('alert-row')).toHaveLength(2);
    fireEvent.change(screen.getByPlaceholderText('Buscar ticker'), { target: { value: 'AAPL' } });
    const row = screen.getByTestId('alert-row');
    fireEvent.click(within(row).getByRole('button'));
    expect(within(row).getByRole('button')).toHaveAttribute('aria-expanded', 'true');
    fireEvent.click(screen.getByRole('button', { name: 'Reintentar' }));
    expect(screen.getByRole('button', { name: 'Nueva alerta' })).toBeDisabled();
    expect(mocks.mutate).not.toHaveBeenCalled();
    await act(async () => finish({ result: { ok: true, alerts: saved.alerts }, telegramStatus: null, recent: saved.recent }));
    await waitFor(() => expect(screen.getByRole('button', { name: 'Nueva alerta' })).toBeEnabled());
    expect(screen.getByRole('button', { name: 'Test delivery preferences' })).toBeVisible();
    expect(screen.getAllByTestId('alert-row')).toHaveLength(1);
    expect(screen.getByTestId('alerts-channels-once')).toHaveTextContent('Canales: En la app · Correo');
});
