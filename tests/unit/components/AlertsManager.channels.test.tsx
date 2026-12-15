import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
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
import { createAlertResult } from '@/lib/actions/alerts.actions';
import { fetchDeliveryChannels, type DeliveryChannelsData } from '@/lib/alerts/delivery-channels-fetch';
import { LocaleProvider } from '@/lib/i18n/client';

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

describe('alert form: channel summary without blocking in-app creation', () => {
    beforeEach(() => {
        params.value = '';
        readTelegram.mockReset().mockImplementation(async () => telegram);
        vi.mocked(createAlertResult).mockClear();
        vi.mocked(fetchDeliveryChannels).mockReset().mockImplementation(async () => ({ ...delivery }));
    });

    it('reopening while the shared GET is in flight resolves the new dialog and in-app creation stays available', async () => {
        let finish!: (data: typeof delivery) => void;
        const pending = new Promise<typeof delivery>(resolve => { finish = resolve; });
        vi.mocked(fetchDeliveryChannels).mockReturnValue(pending);
        telegramOn();
        params.value = 'symbol=AAPL&type=price_above&value=150';
        render(<AlertsManager />);
        const dialog = await screen.findByRole('dialog');
        const blocked = screen.getByRole('button', { name: 'Crear alerta' });
        expect(blocked).toBeEnabled();
        expect(screen.getByRole('status')).toHaveTextContent('Consultando tus canales');
        fireEvent.keyDown(dialog, { key: 'Escape', code: 'Escape' });
        await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
        const trigger = screen.getByRole('button', { name: 'Nueva alerta' });
        await waitFor(() => expect(trigger).toBeEnabled());
        fireEvent.click(trigger);
        expect(screen.getByRole('button', { name: 'Crear alerta' })).toBeEnabled();
        expect(fetchDeliveryChannels).toHaveBeenCalledTimes(2);
        await act(async () => { finish({ ...delivery }); });
        expect(await screen.findByText(/también te avisaremos fuera de la app/)).toBeVisible();
        fireEvent.click(screen.getByText('Ver el detalle de cada aviso'));
        expect(screen.getByText(/Telegram: te llegará por Telegram/)).toBeVisible();
        expect(screen.getByRole('button', { name: 'Crear alerta' })).toBeEnabled();
        expect(createAlertResult).not.toHaveBeenCalled();
    });

    it('waits for overview when delivery GET finishes first, then warns known-off channels without blocking', async () => {
        let finish!: (status: typeof telegram) => void;
        readTelegram.mockReturnValueOnce(new Promise<typeof telegram>(resolve => { finish = resolve; }));
        noChannels();
        params.value = 'symbol=AAPL&type=price_above&value=150';
        render(<AlertsManager />);
        await act(async () => {});
        expect(fetchDeliveryChannels).toHaveBeenCalledTimes(1);
        expect(readTelegram).toHaveBeenCalledTimes(1);
        expect(screen.getByText('Consultando tus canales…')).toBeVisible();
        const submit = screen.getByRole('button', { name: 'Crear alerta' });
        expect(submit).toBeEnabled();
        await act(async () => finish({ configured: false }));
        expect(await screen.findByText(/Solo la verás en la app/)).toBeVisible();
        expect(submit).toBeEnabled();
    });

    it('uses the explicit unknown-channel fallback if overview fails after delivery resolves', async () => {
        let fail!: (reason: Error) => void;
        readTelegram.mockReturnValueOnce(new Promise((_, reject) => { fail = reject; }));
        noChannels();
        params.value = 'symbol=AAPL&type=price_above&value=150';
        render(<AlertsManager />);
        await act(async () => {});
        const submit = screen.getByRole('button', { name: 'Crear alerta' });
        expect(submit).toBeEnabled();
        await act(async () => fail(new Error('offline')));
        expect(await screen.findByText(/no podemos confirmar qué canales externos/)).toBeVisible();
        expect(submit).toBeEnabled();
    });

    it('uses the same bounded fallback when overview never settles', async () => {
        vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] });
        try {
            readTelegram.mockReturnValueOnce(new Promise(() => {}));
            noChannels();
            params.value = 'symbol=AAPL&type=price_above&value=150';
            render(<AlertsManager />);
            await act(async () => {});
            const submit = screen.getByRole('button', { name: 'Crear alerta' });
            expect(submit).toBeEnabled();
            await act(async () => { await vi.advanceTimersByTimeAsync(10_000); });
            expect(screen.getByText(/no podemos confirmar qué canales externos/)).toBeVisible();
            expect(submit).toBeEnabled();
            expect(createAlertResult).not.toHaveBeenCalled();
        } finally {
            vi.useRealTimers();
        }
    });

    it.each([
        ['es', 'Crear alerta', 'Volver a consultar canales', 'No se pudieron consultar tus canales. Vuelve a comprobarlos antes de guardar la alerta.'],
        ['en', 'Create alert', 'Check channels again', 'We could not check your channels. Check them again before saving this alert.'],
    ] as const)('un fallo del GET de canales avisa, permite reintentar y no bloquea el alta en la app (%s)', async (locale, label, retry, copy) => {
        telegramOn();
        params.value = 'symbol=AAPL&type=price_above&value=150';
        vi.mocked(fetchDeliveryChannels).mockRejectedValueOnce(new Error('offline'));
        render(<LocaleProvider locale={locale}><AlertsManager /></LocaleProvider>);
        expect(await screen.findByText(copy)).toBeVisible();
        const submit = screen.getByRole('button', { name: label });
        expect(submit).toBeEnabled();
        fireEvent.click(screen.getByRole('button', { name: retry }));
        await waitFor(() => expect(submit).toBeEnabled());
        expect(fetchDeliveryChannels).toHaveBeenCalledTimes(2);
        expect(screen.getByDisplayValue('150')).toBeVisible();
        expect(screen.queryByText(copy)).not.toBeInTheDocument();
        expect(createAlertResult).not.toHaveBeenCalled();
    });

    it('sin canal activo: muestra el estado real, enlaza a canales y permite el alta en la app', async () => {
        params.value = '';
        noChannels();
        await openCreateDialog();
        await waitFor(() => expect(screen.getByText(/Solo la verás en la app/)).toBeVisible());
        fireEvent.click(screen.getByText('Ver el detalle de cada aviso'));
        expect(screen.getByText(/Telegram aún no está activado/)).toBeVisible();
        expect(screen.getByText(/El correo aún no está activado\. No se enviarán avisos por correo\./)).toBeVisible();
        expect(screen.getByText(/Se dispara cada vez que se cumple/)).toBeVisible();
        expect(screen.getByRole('button', { name: 'Crear alerta' })).toBeEnabled();
        expect(screen.getByRole('button', { name: 'Ir a Canales de entrega' })).toBeVisible();
    });

    it('muestra una sola acción de canales aunque correo y push estén apagados', async () => {
        params.value = '';
        noChannels();
        delivery.emailStatus = { email: 'nico@example.com', smtp: true, preferences: [{ event_type: 'price_alert', enabled: false }] };
        await openCreateDialog();
        await screen.findByText(/Solo la verás en la app/);
        expect(screen.getAllByRole('button', { name: 'Ir a Canales de entrega' })).toHaveLength(1);
    });

    it('con Telegram activo: el resumen lo dice y el alta queda permitida', async () => {
        params.value = '';
        telegramOn();
        await openCreateDialog();
        await waitFor(() =>
            expect(screen.getByText(/también te avisaremos fuera de la app/)).toBeVisible(),
        );
        fireEvent.click(screen.getByText('Ver el detalle de cada aviso'));
        expect(screen.getByText(/Telegram: te llegará por Telegram/)).toBeVisible();
        expect(screen.getByText(/El correo aún no está activado\. No se enviarán avisos por correo\./)).toBeVisible();
        expect(screen.queryByText(/avisos solo llegan en la app/)).not.toBeInTheDocument();
        expect(screen.queryByText(/Solo la verás en la app/)).not.toBeInTheDocument();
        expect(screen.getByRole('button', { name: 'Crear alerta' })).toBeEnabled();
    });

    it('noticias sin canal: no se bloquea, solo se avisa de que es solo en la app', async () => {
        params.value = 'symbol=AAPL&type=news';
        noChannels();
        render(<AlertsManager />);
        await waitFor(() =>
            expect(screen.getByText(/Solo la verás en la app/)).toBeVisible(),
        );
        fireEvent.click(screen.getByText('Ver el detalle de cada aviso'));
        expect(screen.getByText(/solo se ve en la app/)).toBeVisible();
        expect(screen.queryByText(/Solo la verás en la app/)).not.toBeInTheDocument();
        expect(screen.getByRole('button', { name: 'Crear alerta' })).toBeEnabled();
        expect(screen.getByText(/una vez por cada evento nuevo/)).toBeVisible();
    });
});
