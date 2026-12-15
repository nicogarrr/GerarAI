import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const api = vi.hoisted(() => ({
    getPushStatus: vi.fn(),
    registerPushDevice: vi.fn(),
    removePushDevice: vi.fn(),
    setPushPreference: vi.fn(),
    getEmailAlertStatus: vi.fn(),
    setEmailAlertPreference: vi.fn(),
    getTelegramStatus: vi.fn(),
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
    getTelegramStatus: api.getTelegramStatus,
    getTelegramSubscriptions: api.getTelegramSubscriptions,
    setTelegramSubscription: api.setTelegramSubscription,
}));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: async () => ({ id: 'test' }) }));
vi.mock('@/lib/pwa/platform', () => ({
    isIos: () => false,
    isStandalone: () => false,
}));
vi.mock('sonner', () => ({ toast: toastApi }));

import DeliveryChannelsPanel from '@/components/alerts/DeliveryChannelsPanel';
import { GET as readChannels } from '@/app/api/alerts/delivery-channels/route';

// Se ejercitan el panel, la GET compartida y la ruta real; solo se simulan
// la red y las acciones externas. Nunca se envían avisos ni se guarda nada.
const http = vi.fn(readChannels);
afterEach(() => { vi.unstubAllGlobals(); });
beforeEach(() => {
    vi.clearAllMocks();
    vi.stubGlobal('fetch', http);
    api.getTelegramStatus.mockResolvedValue({ configured: true });
    api.getPushStatus.mockResolvedValue({
        enabled: false,
        public_key: null,
        devices: 0,
        preferences: [],
    });
    const types = ['price_alert', 'thesis_broken', 'daily_digest'];
    const email = types.map(event_type => ({ event_type, enabled: false }));
    const telegram = types.map(event_type => ({ event_type, enabled: false, chat_id: '123456' }));
    api.getEmailAlertStatus.mockResolvedValue({ email: 'usuario@example.com', smtp: true, preferences: email });
    api.getTelegramSubscriptions.mockResolvedValue(telegram);
    api.setEmailAlertPreference.mockImplementation(async (type, enabled) => {
        email[types.indexOf(type)].enabled = enabled;
    });
    api.setTelegramSubscription.mockImplementation(async (type, enabled) => {
        const item = telegram[types.indexOf(type)];
        item.enabled = enabled;
        return item;
    });
});

describe('DeliveryChannelsPanel', () => {
    it('con los tres canales apagados por el servidor lo dice y no ofrece activar nada', async () => {
        api.getTelegramStatus.mockResolvedValue({ configured: false });
        api.getEmailAlertStatus.mockResolvedValue({ email: null, smtp: false, preferences: [] });
        api.getPushStatus.mockResolvedValue({ enabled: false, public_key: null, devices: 0, preferences: [] });

        render(<DeliveryChannelsPanel />);

        const hint = await screen.findByTestId('channels-server-admin');
        expect(hint).toBeInTheDocument();
        // La pantalla no nombra variables de entorno: es guía de administración.
        expect(hint.textContent).not.toContain('TELEGRAM_BOT_TOKEN');
        expect(hint.textContent).not.toContain('SMTP_HOST');
        expect(hint.textContent).not.toContain('VAPID');
        expect(hint.textContent).toContain('administrador');
        // Sin la CTA contradictoria de «activar un canal en un paso».
        expect(screen.queryByTestId('channels-next-step')).not.toBeInTheDocument();
    });

    it('con un canal degradado (sin dato) no afirma «todo apagado por el servidor»', async () => {
        api.getTelegramStatus.mockResolvedValue({ configured: false });
        api.getEmailAlertStatus.mockRejectedValue(new Error('section down'));
        api.getPushStatus.mockResolvedValue({ enabled: false, public_key: null, devices: 0, preferences: [] });

        render(<DeliveryChannelsPanel />);

        // Correo desconocido: el aviso de administrador no puede afirmarse.
        await screen.findAllByText(/Telegram no está configurado/);
        expect(screen.queryByTestId('channels-server-admin')).not.toBeInTheDocument();
    });

    it('con al menos un canal activable por el usuario no muestra el aviso de administrador', async () => {
        render(<DeliveryChannelsPanel />);

        // El montaje por defecto tiene Telegram configurado y vinculado: hay
        // algo que el usuario sí puede activar. Esperar a la carga completa
        // antes de afirmar la ausencia del aviso.
        const telegramSection = await screen.findByTestId('telegram-notifications');
        await within(telegramSection).findAllByRole('checkbox');
        expect(screen.queryByTestId('channels-server-admin')).not.toBeInTheDocument();
    });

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

    it('chat guardado sin servidor: no promete entrega ni activa Telegram con esenciales', async () => {
        api.getTelegramStatus.mockResolvedValue({ configured: false });
        render(<DeliveryChannelsPanel />);
        const telegram = within(screen.getByTestId('telegram-notifications'));
        await telegram.findAllByRole('checkbox');
        expect(screen.queryByText(/Telegram: Listo/)).toBeNull();
        expect(telegram.getByText(/Telegram no está configurado/)).toBeVisible();
        expect(telegram.getAllByRole('checkbox').every(box => box.matches(':disabled'))).toBe(true);
        fireEvent.click(screen.getByRole('button', { name: /Activar esenciales/ }));
        await waitFor(() => expect(toastApi.success).toHaveBeenCalled());
        expect(api.setEmailAlertPreference).toHaveBeenCalledTimes(3);
        expect(api.setTelegramSubscription).not.toHaveBeenCalled();
    });

    it('si se desvincula en otra pestaña no reutiliza el chat antiguo ni deja el estado anterior', async () => {
        api.getEmailAlertStatus.mockResolvedValue({ email: null, smtp: false, preferences: [] });
        render(<DeliveryChannelsPanel />);
        await within(screen.getByTestId('telegram-notifications')).findAllByRole('checkbox');
        api.getTelegramSubscriptions.mockResolvedValue([]);
        fireEvent.click(screen.getByRole('button', { name: /Activar esenciales/ }));
        await screen.findByRole('link', { name: 'Conectar Telegram en Ajustes' });
        expect(api.setTelegramSubscription).not.toHaveBeenCalled();
        expect(toastApi.success).not.toHaveBeenCalled();
        await waitFor(() => expect(toastApi.info).toHaveBeenCalled());
    });

    it.each([401, 503])('si la relectura da HTTP %i no escribe y reintentar solo lee', async status => {
        render(<DeliveryChannelsPanel />);
        const telegram = within(screen.getByTestId('telegram-notifications'));
        await telegram.findAllByRole('checkbox');
        expect(http).toHaveBeenCalledTimes(1);
        http.mockResolvedValueOnce(new Response(null, { status }));
        fireEvent.click(screen.getByRole('button', { name: /Activar esenciales/ }));
        expect(await telegram.findByRole('alert')).toHaveTextContent(/Telegram/);
        expect(screen.queryByText(/Telegram: Listo/)).toBeNull();
        expect(telegram.queryByRole('checkbox')).toBeNull();
        expect(screen.getByRole('button', { name: /Activar esenciales/ })).toBeDisabled();
        fireEvent.click(telegram.getByRole('button', { name: 'Volver a consultar el estado' }));
        await telegram.findAllByRole('checkbox');
        expect(api.setTelegramSubscription).not.toHaveBeenCalled();
        expect(api.setEmailAlertPreference).not.toHaveBeenCalled();
        expect(api.setPushPreference).not.toHaveBeenCalled();
        expect(toastApi.success).not.toHaveBeenCalled();
    });

    it.each(['getTelegramStatus', 'getTelegramSubscriptions', 'getEmailAlertStatus', 'getPushStatus'] as const)(
        'una lectura parcial (%s) no provoca altas parciales ni anuncia éxito',
        async method => {
            render(<DeliveryChannelsPanel />);
            await within(screen.getByTestId('telegram-notifications')).findAllByRole('checkbox');
            api[method].mockRejectedValueOnce(new Error('offline'));
            fireEvent.click(screen.getByRole('button', { name: /Activar esenciales/ }));
            await waitFor(() => expect(toastApi.error).toHaveBeenCalled());
            expect(toastApi.success).not.toHaveBeenCalled();
            expect(api.setTelegramSubscription).not.toHaveBeenCalled();
            expect(api.setEmailAlertPreference).not.toHaveBeenCalled();
            expect(api.setPushPreference).not.toHaveBeenCalled();
        },
    );

    it('no anuncia éxito si el servidor responde pero no guarda una preferencia', async () => {
        api.setEmailAlertPreference.mockResolvedValueOnce(undefined);
        render(<DeliveryChannelsPanel />);
        await within(screen.getByTestId('telegram-notifications')).findAllByRole('checkbox');
        fireEvent.click(screen.getByRole('button', { name: /Activar esenciales/ }));
        await waitFor(() => expect(toastApi.error).toHaveBeenCalled());
        expect(api.setEmailAlertPreference).toHaveBeenCalledTimes(3);
        expect(api.setTelegramSubscription).toHaveBeenCalledTimes(3);
        expect(toastApi.success).not.toHaveBeenCalled();
    });

    it('sin servidor se puede retirar un permiso, pero no reactivarlo', async () => {
        api.getTelegramStatus.mockResolvedValue({ configured: false });
        api.getTelegramSubscriptions.mockResolvedValue([{ event_type: 'price_alert', enabled: true, chat_id: '123456' }]);
        render(<DeliveryChannelsPanel />);
        const telegram = within(screen.getByTestId('telegram-notifications'));
        const box = await telegram.findByRole('checkbox');
        expect(box).toBeEnabled();
        fireEvent.click(box);
        await waitFor(() => expect(box).not.toBeChecked());
        expect(box).toBeDisabled();
        expect(api.setTelegramSubscription).toHaveBeenCalledWith('price_alert', false, '123456');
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

    it('volver a consultar Telegram queda pendiente y no repite ni borra el guardado fallido', async () => {
        api.setTelegramSubscription.mockRejectedValueOnce(new Error('500'));
        render(<DeliveryChannelsPanel />);
        const telegram = within(screen.getByTestId('telegram-notifications'));
        fireEvent.click((await telegram.findAllByRole('checkbox'))[0]);
        expect(await telegram.findByRole('alert')).toHaveTextContent('no reintenta el guardado que falló');
        expect(screen.getByText(/Telegram: Listo/)).toBeVisible();
        let finish!: (data: unknown) => void;
        api.getTelegramSubscriptions.mockReturnValueOnce(new Promise(resolve => { finish = resolve; }));
        const retry = telegram.getByRole('button', { name: 'Volver a consultar el estado' });
        expect(retry).toHaveClass('min-h-11', 'max-w-full', 'whitespace-normal');
        fireEvent.click(retry);
        const pending = telegram.getByRole('button', { name: 'Consultando estado…' });
        expect(pending).toBeDisabled();
        expect(pending).toHaveAttribute('aria-busy', 'true');
        await act(async () => { finish([{ event_type: 'price_alert', enabled: false, chat_id: '123456' }]); });
        expect(api.setTelegramSubscription).toHaveBeenCalledTimes(1);
        expect(telegram.getByRole('alert')).toHaveTextContent('No se pudo guardar');
        expect(telegram.getByRole('checkbox')).not.toBeChecked();
    });

    it('esenciales: con push activado y dispositivos también habilita los 3 tipos push', async () => {
        const preferences: { event_type: string; enabled: boolean }[] = [];
        api.getPushStatus.mockResolvedValue({ enabled: true, public_key: 'BP-test', devices: 2, preferences });
        api.setPushPreference.mockImplementation(async (event_type, enabled) => {
            preferences.push({ event_type, enabled });
        });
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

    it('esenciales: sin ningún canal listo el preset queda deshabilitado y no escribe nada', async () => {
        api.getPushStatus.mockResolvedValue({ enabled: false, public_key: null, devices: 0, preferences: [] });
        api.getEmailAlertStatus.mockResolvedValue({ email: null, smtp: false, preferences: [] });
        api.getTelegramSubscriptions.mockResolvedValue([]);
        render(<DeliveryChannelsPanel />);
        await screen.findByRole('link', { name: 'Conectar Telegram en Ajustes' });

        // Vivo A12: con todos los canales en error el preset se deshabilita
        // (activar algo sin saber por qué canal llegará es un riesgo real).
        const preset = screen.getByRole('button', { name: 'Activar esenciales: Precio, Tesis rota y Resumen diario' });
        expect(preset).toBeDisabled();
        fireEvent.click(preset);

        expect(api.setPushPreference).not.toHaveBeenCalled();
        expect(api.setEmailAlertPreference).not.toHaveBeenCalled();
        expect(api.setTelegramSubscription).not.toHaveBeenCalled();
        expect(toastApi.success).not.toHaveBeenCalled();
        expect(toastApi.info).not.toHaveBeenCalled();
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
        // El chat se ha vinculado en otra pestaña después del montaje.
        let pressed = false;
        api.getTelegramSubscriptions.mockImplementation(async () => (pressed
            ? [{ event_type: 'price_alert', enabled: false, chat_id: '987654' }]
            : []));
        render(<DeliveryChannelsPanel />);
        await screen.findByRole('link', { name: 'Conectar Telegram en Ajustes' });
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
        http.mockRejectedValueOnce(new Error('red caída'));
        render(<DeliveryChannelsPanel />);
        // El catch de loadTelegram (no el else de "sin datos"): error y carga terminada.
        const telegramSection = screen.getByTestId('telegram-notifications');
        expect(await within(telegramSection).findByRole('alert')).toHaveTextContent(/Telegram/);
    });
});
