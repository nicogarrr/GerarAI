import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const api = vi.hoisted(() => ({
    sendDeliveryTest: vi.fn(),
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

vi.mock('@/lib/actions/delivery-test.actions', () => ({ sendDeliveryTest: api.sendDeliveryTest }));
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
    it('con los tres canales apagados por el servidor deja un estado final compacto En la app', async () => {
        api.getTelegramStatus.mockResolvedValue({ configured: false });
        api.getTelegramSubscriptions.mockResolvedValue([]);
        api.getEmailAlertStatus.mockResolvedValue({ email: null, smtp: false, preferences: [] });
        api.getPushStatus.mockResolvedValue({ enabled: false, public_key: null, devices: 0, preferences: [] });

        const { container } = render(<DeliveryChannelsPanel />);

        // El panel no desaparece tras cargar: una sola línea con el estado
        // final y sin botones ni interruptores muertos.
        await screen.findByText(/Tus alertas llegan en la app/);
        expect(container.querySelector('#canales-entrega')).toBeInTheDocument();
        expect(screen.getByText(/En la app: Listo/)).toBeInTheDocument();
        expect(screen.queryByRole('checkbox')).not.toBeInTheDocument();
        expect(screen.queryByRole('button', { name: /Activar esenciales/ })).not.toBeInTheDocument();
        expect(screen.queryByText(/no está activado|no están activados/)).not.toBeInTheDocument();
        // En Ajustes sí es accionable: un desplegable cerrado dice qué
        // falta en el servidor por canal, con guía oficial, sin pedir
        // pegar claves en la pantalla ni prometer una prueba imposible.
        const setup = screen.getByTestId('channels-instance-setup');
        expect(setup).not.toHaveAttribute('open');
        expect(within(setup).getByText(/Configurar esta instancia/)).toBeInTheDocument();
        expect(within(setup).getByText(/TELEGRAM_ENABLED/)).toBeInTheDocument();
        expect(within(setup).getByText(/SMTP/)).toBeInTheDocument();
        expect(within(setup).getByText(/VAPID/)).toBeInTheDocument();
        const guides = within(setup).getAllByRole('link', { name: /Guía oficial/, hidden: true });
        expect(guides.map((link) => link.getAttribute('href'))).toEqual([
            'https://core.telegram.org/bots#how-do-i-create-a-bot',
            'https://support.google.com/accounts/answer/185833',
            'https://developer.mozilla.org/en-US/docs/Web/API/Push_API',
        ]);
        expect(screen.queryByRole('button', { name: /^Probar / })).not.toBeInTheDocument();
    });

    it('con un canal degradado (sin dato) no afirma que le falte configuración', async () => {
        api.getTelegramStatus.mockResolvedValue({ configured: false });
        api.getTelegramSubscriptions.mockResolvedValue([]);
        api.getEmailAlertStatus.mockRejectedValue(new Error('section down'));
        api.getPushStatus.mockResolvedValue({ enabled: false, public_key: null, devices: 0, preferences: [] });

        render(<DeliveryChannelsPanel />);

        await screen.findByTestId('email-load-error');
        expect(screen.queryByText(/no está activado|no están activados/)).not.toBeInTheDocument();
        expect(screen.queryByTestId('telegram-notifications')).not.toBeInTheDocument();
        // Lo desconocido (correo sin leer) no se afirma como falta de
        // configuración; lo apagado explícito sí queda en el desplegable.
        const setup = screen.getByTestId('channels-instance-setup');
        expect(within(setup).getByText(/TELEGRAM_ENABLED/)).toBeInTheDocument();
        expect(within(setup).queryByText(/SMTP/)).not.toBeInTheDocument();
    });

    it('con al menos un canal activable por el usuario el panel se pinta', async () => {
        render(<DeliveryChannelsPanel />);

        // El montaje por defecto tiene Telegram configurado y vinculado: hay
        // algo que el usuario sí puede activar. Esperar a la carga completa
        // antes de afirmar la ausencia del aviso.
        const telegramSection = await screen.findByTestId('telegram-notifications');
        await within(telegramSection).findAllByRole('checkbox');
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

    it('con bot operativo y chat propio, sin chat global, permite optar y probar solo al pulsar', async () => {
        api.getTelegramStatus.mockResolvedValue({
            enabled: true, has_bot_token: true, has_chat_id: false, configured: false,
        });
        api.getEmailAlertStatus.mockResolvedValue({ email: null, smtp: false, preferences: [] });
        render(<DeliveryChannelsPanel />);
        const boxes = await within(screen.getByTestId('telegram-notifications')).findAllByRole('checkbox');
        expect(boxes[0]).toBeEnabled();
        expect(screen.getByRole('button', { name: 'Probar Telegram' })).toBeEnabled();
        expect(screen.queryByTestId('delivery-test-result')).toBeNull();
        expect(api.setTelegramSubscription).not.toHaveBeenCalled();

        fireEvent.click(screen.getByRole('button', { name: /Activar esenciales/ }));
        await waitFor(() => expect(toastApi.success).toHaveBeenCalledOnce());
        expect(api.setTelegramSubscription).toHaveBeenCalledTimes(3);
        expect(api.setTelegramSubscription).toHaveBeenCalledWith('price_alert', true, '123456');
        expect(api.setEmailAlertPreference).not.toHaveBeenCalled();
        expect(api.setPushPreference).not.toHaveBeenCalled();
    });

    it.each([
        ['telegram', 'Prueba entregada por Telegram.'],
        ['email', 'La prueba por Telegram no se pudo entregar.'],
    ])('la prueba manual solo confirma el canal solicitado (respuesta: %s)', async (channel, message) => {
        api.getTelegramStatus.mockResolvedValue({
            enabled: true, has_bot_token: true, has_chat_id: false, configured: false,
        });
        api.sendDeliveryTest.mockResolvedValueOnce({ channel, status: 'delivered', error: null });
        render(<DeliveryChannelsPanel />);
        await within(screen.getByTestId('telegram-notifications')).findAllByRole('checkbox');
        expect(api.sendDeliveryTest).not.toHaveBeenCalled();
        fireEvent.click(screen.getByRole('button', { name: 'Probar Telegram' }));
        expect(await screen.findByTestId('delivery-test-result')).toHaveTextContent(message);
        expect(api.sendDeliveryTest).toHaveBeenCalledExactlyOnceWith('telegram');
        expect(api.setTelegramSubscription).not.toHaveBeenCalled();
    });

    it.each([
        { enabled: false, has_bot_token: true },
        { enabled: true, has_bot_token: false },
    ])('sin bot operativo no habilita altas ni prueba: %o', async flags => {
        api.getTelegramStatus.mockResolvedValue({ ...flags, has_chat_id: true, configured: false });
        api.getEmailAlertStatus.mockResolvedValue({ email: null, smtp: false, preferences: [] });
        render(<DeliveryChannelsPanel />);
        const boxes = await within(screen.getByTestId('telegram-notifications')).findAllByRole('checkbox');
        expect(boxes[0]).toBeDisabled();
        expect(screen.getByRole('button', { name: /Activar esenciales/ })).toBeDisabled();
        expect(screen.queryByRole('button', { name: 'Probar Telegram' })).toBeNull();
        expect(api.setTelegramSubscription).not.toHaveBeenCalled();
    });

    it.each([null, '-123', '987654'])('sin un único chat privado no permite altas ni pruebas: %s', async chatId => {
        api.getTelegramStatus.mockResolvedValue({
            enabled: true, has_bot_token: true, has_chat_id: true, configured: true,
        });
        api.getTelegramSubscriptions.mockResolvedValue([
            { chat_id: chatId, enabled: false, event_type: 'price_alert' },
            { chat_id: chatId === '987654' ? '123456' : chatId, enabled: false, event_type: 'daily_digest' },
        ]);
        api.getEmailAlertStatus.mockResolvedValue({ email: null, smtp: false, preferences: [] });
        render(<DeliveryChannelsPanel />);
        const section = within(screen.getByTestId('telegram-notifications'));
        await waitFor(() => expect(section.queryByTestId('telegram-loading-space')).toBeNull());
        expect(section.queryAllByRole('checkbox')).toHaveLength(0);
        expect(screen.getByRole('button', { name: /Activar esenciales/ })).toBeDisabled();
        expect(screen.queryByRole('button', { name: 'Probar Telegram' })).toBeNull();
        expect(api.setTelegramSubscription).not.toHaveBeenCalled();
    });

    it('chat guardado sin servidor: no promete entrega ni activa Telegram con esenciales', async () => {
        api.getTelegramStatus.mockResolvedValue({ configured: false });
        render(<DeliveryChannelsPanel />);
        const telegram = within(screen.getByTestId('telegram-notifications'));
        await telegram.findAllByRole('checkbox');
        expect(screen.queryByText(/Telegram: Listo/)).toBeNull();
        expect(telegram.queryByText(/Telegram no está configurado/)).toBeNull();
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
