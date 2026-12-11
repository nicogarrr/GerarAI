import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const api = vi.hoisted(() => ({
    getPushStatus: vi.fn(),
    registerPushDevice: vi.fn(),
    removePushDevice: vi.fn(),
    setPushPreference: vi.fn(),
    getEmailAlertStatus: vi.fn(),
    setEmailAlertPreference: vi.fn(),
    getTelegramSubscriptions: vi.fn(),
    setTelegramSubscription: vi.fn(),
}));

const toastApi = vi.hoisted(() => ({
    success: vi.fn(),
    error: vi.fn(),
    info: vi.fn(),
}));

vi.mock('@/lib/actions/push.actions', () => ({
    getPushStatus: api.getPushStatus,
    registerPushDevice: api.registerPushDevice,
    removePushDevice: api.removePushDevice,
    setPushPreference: api.setPushPreference,
}));
vi.mock('@/lib/actions/email-alerts.actions', () => ({
    getEmailAlertStatus: api.getEmailAlertStatus,
    setEmailAlertPreference: api.setEmailAlertPreference,
}));
vi.mock('@/lib/actions/telegram.actions', () => ({
    getTelegramSubscriptions: api.getTelegramSubscriptions,
    setTelegramSubscription: api.setTelegramSubscription,
}));
const flags = vi.hoisted(() => ({ throwFetch: false }));
vi.mock('@/lib/alerts/delivery-channels-fetch', () => ({
    fetchDeliveryChannels: async () => {
        if (flags.throwFetch) throw new Error('red caída');
        return {
        telegramSubs: await api.getTelegramSubscriptions().catch(() => null),
        emailStatus: await api.getEmailAlertStatus().catch(() => null),
        pushStatus: await api.getPushStatus().catch(() => null),
        };
    },
}));
vi.mock('@/lib/pwa/platform', () => ({
    isIos: () => false,
    isStandalone: () => false,
}));
vi.mock('sonner', () => ({ toast: toastApi }));

import DeliveryChannelsPanel from '@/components/alerts/DeliveryChannelsPanel';

beforeEach(() => {
    vi.clearAllMocks();
    flags.throwFetch = false;
    api.getPushStatus.mockResolvedValue({
        enabled: false,
        public_key: null,
        devices: 0,
        preferences: [],
    });
    api.getEmailAlertStatus.mockResolvedValue({
        email: 'usuario@example.com',
        smtp: true,
        preferences: [
            { event_type: 'price_alert', enabled: false },
            { event_type: 'thesis_broken', enabled: false },
            { event_type: 'daily_digest', enabled: false },
        ],
    });
    api.getTelegramSubscriptions.mockResolvedValue([
        { event_type: 'price_alert', enabled: false, chat_id: '123456' },
        { event_type: 'thesis_broken', enabled: false, chat_id: '123456' },
        { event_type: 'daily_digest', enabled: false, chat_id: '123456' },
    ]);
    api.setEmailAlertPreference.mockResolvedValue(undefined);
    api.setTelegramSubscription.mockResolvedValue({
        event_type: 'price_alert',
        enabled: true,
        chat_id: '123456',
    });
});

describe('DeliveryChannelsPanel', () => {
    it('muestra toggles de Telegram cuando está vinculado y guarda cambios explícitos', async () => {
        render(<DeliveryChannelsPanel />);

        const telegramSection = screen.getByTestId('telegram-notifications');
        const boxes = await within(telegramSection).findAllByRole('checkbox');
        expect(boxes).toHaveLength(3);
        expect(boxes.every((box) => !(box as HTMLInputElement).checked)).toBe(true);

        fireEvent.click(boxes[0]);
        await waitFor(() =>
            expect(api.setTelegramSubscription).toHaveBeenCalledWith('price_alert', true, '123456'),
        );
    });

    it('sin Telegram vinculado enlaza a Ajustes sin inventar toggles', async () => {
        api.getTelegramSubscriptions.mockResolvedValue([
            { event_type: 'price_alert', enabled: false, chat_id: null },
        ]);
        render(<DeliveryChannelsPanel />);

        const link = await screen.findByRole('link', { name: 'Conectar Telegram en Ajustes' });
        expect(link).toHaveAttribute('href', '/settings/conexiones');
    });

    it('el botón de esenciales puede partir el texto en 375px (sin nowrap que ensanche la página)', async () => {
        render(<DeliveryChannelsPanel />);
        await within(screen.getByTestId('telegram-notifications')).findAllByRole('checkbox');
        const button = screen.getByRole('button', {
            name: 'Activar esenciales: Precio, Tesis rota y Resumen diario',
        });
        expect(button).toHaveClass('whitespace-normal', 'max-w-full', 'h-auto');
    });

    it('el botón de esenciales solo actúa al pulsar y habilita los 3 tipos en canales listos', async () => {
        render(<DeliveryChannelsPanel />);
        await within(screen.getByTestId('telegram-notifications')).findAllByRole('checkbox');

        expect(api.setEmailAlertPreference).not.toHaveBeenCalled();
        expect(api.setTelegramSubscription).not.toHaveBeenCalled();
        expect(api.setPushPreference).not.toHaveBeenCalled();

        fireEvent.click(
            screen.getByRole('button', { name: 'Activar esenciales: Precio, Tesis rota y Resumen diario' }),
        );

        await waitFor(() => expect(api.setEmailAlertPreference).toHaveBeenCalledTimes(3));
        expect(api.setEmailAlertPreference).toHaveBeenCalledWith('price_alert', true);
        expect(api.setEmailAlertPreference).toHaveBeenCalledWith('thesis_broken', true);
        expect(api.setEmailAlertPreference).toHaveBeenCalledWith('daily_digest', true);

        expect(api.setTelegramSubscription).toHaveBeenCalledTimes(3);
        expect(api.setTelegramSubscription).toHaveBeenCalledWith('price_alert', true, '123456');
        expect(api.setTelegramSubscription).toHaveBeenCalledWith('thesis_broken', true, '123456');
        expect(api.setTelegramSubscription).toHaveBeenCalledWith('daily_digest', true, '123456');

        // Push sin dispositivos registrados no se intenta activar.
        expect(api.setPushPreference).not.toHaveBeenCalled();
        await waitFor(() => expect(toastApi.success).toHaveBeenCalled());
    });

    it('se pliega y despliega con el botón de chevrón (aria-expanded lo refleja)', async () => {
        render(<DeliveryChannelsPanel />);
        await within(screen.getByTestId('telegram-notifications')).findAllByRole('checkbox');

        const toggle = screen.getAllByRole('button', { expanded: true })[0];
        fireEvent.click(toggle);
        expect(screen.queryByTestId('telegram-notifications')).not.toBeInTheDocument();

        const toggleClosed = screen.getAllByRole('button', { expanded: false })[0];
        fireEvent.click(toggleClosed);
        expect(await screen.findByTestId('telegram-notifications')).toBeInTheDocument();
    });

    it('si la carga falla, no afirma que Telegram esté desconectado', async () => {
        api.getTelegramSubscriptions.mockRejectedValue(new Error('red caída'));
        render(<DeliveryChannelsPanel />);

        const telegramSection = screen.getByTestId('telegram-notifications');
        expect(await within(telegramSection).findByRole('alert')).toHaveTextContent(/Telegram/);
        expect(within(telegramSection).queryByRole('checkbox')).toBeNull();
        expect(within(telegramSection).queryByRole('link', { name: 'Conectar Telegram en Ajustes' })).toBeNull();
    });

    it('si guardar un toggle de Telegram falla muestra un alert y desbloquea el fieldset', async () => {
        api.setTelegramSubscription.mockRejectedValue(new Error('500'));
        render(<DeliveryChannelsPanel />);

        const telegramSection = screen.getByTestId('telegram-notifications');
        const boxes = await within(telegramSection).findAllByRole('checkbox');
        fireEvent.click(boxes[0]);

        expect(await within(telegramSection).findByRole('alert')).toBeInTheDocument();
        await waitFor(() => expect(within(telegramSection).getByRole('group')).not.toBeDisabled());
    });

    it('«Reintentar todo» vuelve a consultar Telegram sin repetir ni borrar el guardado fallido', async () => {
        const { ALERTS_RETRY_ALL_EVENT } = await import('@/lib/alerts/retry-all');
        api.setTelegramSubscription.mockRejectedValueOnce(new Error('500'));
        render(<DeliveryChannelsPanel />);
        const telegram = within(screen.getByTestId('telegram-notifications'));
        fireEvent.click((await telegram.findAllByRole('checkbox'))[0]);
        expect(await telegram.findByRole('alert')).toHaveTextContent('no reintenta el guardado que falló');
        expect(screen.getByText(/Telegram: Listo/)).toBeVisible();
        let finish!: (data: unknown) => void;
        api.getTelegramSubscriptions.mockReturnValueOnce(new Promise(resolve => { finish = resolve; }));
        // Ya no hay botón propio por canal: la única vía es «Reintentar todo».
        expect(telegram.queryByRole('button', { name: 'Volver a consultar el estado' })).toBeNull();
        act(() => { window.dispatchEvent(new Event(ALERTS_RETRY_ALL_EVENT)); });
        expect(screen.getByText(/Telegram: Consultando estado/)).toBeVisible();
        await act(async () => { finish([{ event_type: 'price_alert', enabled: false, chat_id: '123456' }]); });
        expect(api.setTelegramSubscription).toHaveBeenCalledTimes(1);
        expect(telegram.getByRole('alert')).toHaveTextContent('No se pudo guardar');
        expect(telegram.getByRole('checkbox')).not.toBeChecked();
    });

    it('esenciales: con push activado y dispositivos también habilita los 3 tipos push', async () => {
        api.getPushStatus.mockResolvedValue({
            enabled: true,
            public_key: 'BP-test',
            devices: 2,
            preferences: [],
        });
        api.setPushPreference.mockResolvedValue(undefined);
        render(<DeliveryChannelsPanel />);
        await within(screen.getByTestId('telegram-notifications')).findAllByRole('checkbox');

        fireEvent.click(
            screen.getByRole('button', { name: 'Activar esenciales: Precio, Tesis rota y Resumen diario' }),
        );

        await waitFor(() => expect(api.setPushPreference).toHaveBeenCalledTimes(3));
        expect(api.setPushPreference).toHaveBeenCalledWith('price_alert', true);
        expect(api.setPushPreference).toHaveBeenCalledWith('thesis_broken', true);
        expect(api.setPushPreference).toHaveBeenCalledWith('daily_digest', true);
        await waitFor(() => expect(toastApi.success).toHaveBeenCalled());
    });

    it('esenciales: sin ningún canal listo informa con toast y no escribe nada', async () => {
        api.getPushStatus.mockResolvedValue({ enabled: false, public_key: null, devices: 0, preferences: [] });
        api.getEmailAlertStatus.mockResolvedValue({ email: null, smtp: false, preferences: [] });
        api.getTelegramSubscriptions.mockResolvedValue([]);
        render(<DeliveryChannelsPanel />);
        await screen.findByTestId('telegram-notifications');

        fireEvent.click(
            screen.getByRole('button', { name: 'Activar esenciales: Precio, Tesis rota y Resumen diario' }),
        );

        await waitFor(() => expect(toastApi.info).toHaveBeenCalled());
        expect(api.setPushPreference).not.toHaveBeenCalled();
        expect(api.setEmailAlertPreference).not.toHaveBeenCalled();
        expect(api.setTelegramSubscription).not.toHaveBeenCalled();
        expect(toastApi.success).not.toHaveBeenCalled();
    });

    it('esenciales: si alguna escritura falla avisa con toast de error (no de éxito)', async () => {
        api.setEmailAlertPreference
            .mockResolvedValueOnce(undefined)
            .mockRejectedValueOnce(new Error('smtp caído'))
            .mockResolvedValueOnce(undefined);
        render(<DeliveryChannelsPanel />);
        await within(screen.getByTestId('telegram-notifications')).findAllByRole('checkbox');

        fireEvent.click(
            screen.getByRole('button', { name: 'Activar esenciales: Precio, Tesis rota y Resumen diario' }),
        );

        await waitFor(() => expect(toastApi.error).toHaveBeenCalled());
        expect(toastApi.success).not.toHaveBeenCalled();
    });

    it('esenciales: el chat de Telegram se lee con getTelegramSubscriptions al pulsar (no solo del montaje)', async () => {
        // Montaje sin chat conocido; al pulsar la acción devuelve el chat. Sin el
        // import de getTelegramSubscriptions el `typeof` cae a null y Telegram no se activa.
        let pressed = false;
        api.getTelegramSubscriptions.mockImplementation(async () => (pressed
            ? [{ event_type: 'price_alert', enabled: false, chat_id: '987654' }]
            : []));
        render(<DeliveryChannelsPanel />);
        await screen.findByTestId('telegram-notifications');
        pressed = true;
        fireEvent.click(
            screen.getByRole('button', { name: 'Activar esenciales: Precio, Tesis rota y Resumen diario' }),
        );
        await waitFor(() => expect(api.setTelegramSubscription).toHaveBeenCalledTimes(3));
        expect(api.setTelegramSubscription).toHaveBeenCalledWith('price_alert', true, '987654');
    });
});

describe('DeliveryChannelsPanel (GET compartida rota)', () => {
    it('si la GET compartida rechaza entera muestra el alert de Telegram y termina de cargar', async () => {
        flags.throwFetch = true;
        render(<DeliveryChannelsPanel />);
        // El catch de loadTelegram (no el else de "sin datos"): error y carga terminada.
        const telegramSection = screen.getByTestId('telegram-notifications');
        expect(await within(telegramSection).findByRole('alert')).toHaveTextContent(/Telegram/);
    });
});
