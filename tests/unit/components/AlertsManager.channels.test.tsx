import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

const params = vi.hoisted(() => ({ value: '' }));
const telegram = vi.hoisted(() => ({ configured: true }));
const delivery = vi.hoisted(() => ({
    telegramSubs: [] as { chat_id: string | null; enabled: boolean; event_type: string }[],
    emailStatus: null as { email: string | null; smtp: boolean; preferences: { event_type: string; enabled: boolean }[] } | null,
    pushStatus: null as { enabled: boolean; public_key: string | null; devices: number; preferences: { event_type: string; enabled: boolean }[] } | null,
}));

vi.mock('next/navigation', () => ({ useSearchParams: () => new URLSearchParams(params.value) }));
vi.mock('@/lib/actions/alerts.actions', () => ({
    createAlertResult: vi.fn(), deleteAlert: vi.fn(),
    getUserAlertsResult: vi.fn(async () => ({ ok: true, alerts: [] })),
    getRecentTriggeredAlerts: vi.fn(async () => []),
}));
vi.mock('@/lib/actions/telegram.actions', () => ({
    getTelegramStatus: vi.fn(async () => telegram),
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

const noChannels = () => {
    telegram.configured = false;
    delivery.telegramSubs = [];
    delivery.emailStatus = { email: 'nico@example.com', smtp: false, preferences: [] };
    delivery.pushStatus = { enabled: true, public_key: 'k', devices: 0, preferences: [] };
};

const telegramOn = () => {
    telegram.configured = true;
    delivery.telegramSubs = [{ chat_id: '123', enabled: true, event_type: 'price_alert' }];
    delivery.emailStatus = { email: 'nico@example.com', smtp: false, preferences: [] };
    delivery.pushStatus = { enabled: true, public_key: 'k', devices: 0, preferences: [] };
};

async function openCreateDialog() {
    render(<AlertsManager />);
    const trigger = screen.getByRole('button', { name: 'Nueva alerta' });
    await waitFor(() => expect(trigger).toBeEnabled());
    fireEvent.click(trigger);
    expect(screen.getByRole('dialog')).toBeVisible();
}

describe('alert form: channel summary and creation block', () => {
    it('sin canal activo: muestra el estado real y bloquea el alta de precio', async () => {
        params.value = '';
        noChannels();
        await openCreateDialog();
        await waitFor(() => expect(screen.getByText(/Sin canal activo/)).toBeVisible());
        expect(screen.getByText(/Telegram sin configurar en el servidor/)).toBeVisible();
        expect(screen.getByText(/Correo sin configurar en el servidor/)).toBeVisible();
        expect(screen.getByText(/Se dispara cada vez que se cumple/)).toBeVisible();
        expect(screen.getByRole('button', { name: 'Crear alerta' })).toBeDisabled();
        expect(screen.getByRole('button', { name: 'Ir a Canales de entrega' })).toBeVisible();
    });

    it('muestra una sola acción de canales aunque correo y push estén apagados', async () => {
        params.value = '';
        noChannels();
        delivery.emailStatus = { email: 'nico@example.com', smtp: true, preferences: [{ event_type: 'price_alert', enabled: false }] };
        await openCreateDialog();
        await screen.findByText(/Sin canal activo/);
        expect(screen.getAllByRole('button', { name: 'Ir a Canales de entrega' })).toHaveLength(1);
    });

    it('con Telegram activo: el resumen lo dice y el alta queda permitida', async () => {
        params.value = '';
        telegramOn();
        await openCreateDialog();
        await waitFor(() =>
            expect(screen.getByText(/Telegram: te llegará por Telegram/)).toBeVisible(),
        );
        expect(screen.queryByText(/Sin canal activo/)).not.toBeInTheDocument();
        expect(screen.getByRole('button', { name: 'Crear alerta' })).toBeEnabled();
    });

    it('noticias sin canal: no se bloquea, solo se avisa de que es solo en la app', async () => {
        params.value = 'symbol=AAPL&type=news';
        noChannels();
        render(<AlertsManager />);
        await waitFor(() =>
            expect(screen.getByText(/solo llega en la app/)).toBeVisible(),
        );
        expect(screen.queryByText(/Sin canal activo/)).not.toBeInTheDocument();
        expect(screen.getByRole('button', { name: 'Crear alerta' })).toBeEnabled();
        expect(screen.getByText(/una vez por cada evento nuevo/)).toBeVisible();
    });
});
