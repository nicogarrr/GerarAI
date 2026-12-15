import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
    status: vi.fn(),
    register: vi.fn(),
    remove: vi.fn(),
    pref: vi.fn(),
}));
vi.mock('@/lib/actions/push.actions', () => ({
    getPushStatus: mocks.status,
    registerPushDevice: mocks.register,
    removePushDevice: mocks.remove,
    setPushPreference: mocks.pref,
}));
vi.mock('@/lib/alerts/delivery-channels-fetch', () => ({
    fetchDeliveryChannels: async () => ({
        telegramSubs: null,
        emailStatus: null,
        pushStatus: await mocks.status().catch(() => null),
    }),
}));

import PushNotifications, { PUSH_TYPE_LABELS, urlBase64ToBytes } from '@/components/alerts/PushNotifications';

const PREFS = Object.keys(PUSH_TYPE_LABELS).map((event_type) => ({ event_type, enabled: false }));
const READY = { enabled: true, public_key: 'AQID-g', devices: 0, preferences: PREFS };

type Sub = { endpoint: string; getKey: (n: string) => ArrayBuffer; unsubscribe: () => Promise<boolean> };

function setBrowser(opts: { ua?: string; standalone?: boolean; push?: boolean; permission?: NotificationPermission; sub?: Sub | null }) {
    const state = { sub: opts.sub ?? null };
    const pushManager = {
        getSubscription: vi.fn(async () => state.sub),
        subscribe: vi.fn(async () => {
            state.sub = {
                endpoint: 'https://fcm.googleapis.com/fcm/send/xyz',
                getKey: () => new Uint8Array([1, 2, 3, 250]).buffer,
                unsubscribe: vi.fn(async () => true),
            };
            return state.sub;
        }),
    };
    const registration = { pushManager };
    Object.defineProperty(window.navigator, 'userAgent', { value: opts.ua ?? 'Mozilla/5.0 Chrome', configurable: true });
    window.matchMedia = vi.fn().mockReturnValue({ matches: opts.standalone ?? false }) as never;
    if (opts.push === false) {
        delete (navigator as unknown as Record<string, unknown>).serviceWorker;
        delete (window as unknown as Record<string, unknown>).PushManager;
    } else {
        Object.defineProperty(navigator, 'serviceWorker', {
            value: { ready: Promise.resolve(registration), getRegistration: vi.fn(async () => registration) },
            configurable: true,
        });
        (window as unknown as Record<string, unknown>).PushManager = class {};
    }
    (window as unknown as Record<string, unknown>).Notification = Object.assign(vi.fn(), {
        permission: opts.permission ?? (opts.sub ? 'granted' : 'default'),
        requestPermission: vi.fn(async () => 'granted'),
    });
    return { pushManager, state };
}

beforeEach(() => {
    vi.resetAllMocks();
    mocks.status.mockResolvedValue(READY);
});
afterEach(() => vi.restoreAllMocks());

describe('PushNotifications', () => {
    it('explains the install step on iPhone outside the installed app', async () => {
        setBrowser({ ua: 'Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)', standalone: false });
        render(<PushNotifications />);
        expect(await screen.findByTestId('push-ios')).toHaveTextContent('Añadir a pantalla de inicio');
        expect(screen.queryByRole('button')).not.toBeInTheDocument();
    });

    it('says so when the browser has no push support', async () => {
        setBrowser({ push: false });
        render(<PushNotifications />);
        expect(await screen.findByTestId('push-unsupported')).toHaveTextContent('Telegram');
    });

    it('explains a blocked permission and renders nothing with an unconfigured server', async () => {
        setBrowser({ permission: 'denied' });
        const view = render(<PushNotifications />);
        expect(await screen.findByTestId('push-denied')).toBeVisible();
        view.unmount();
        setBrowser({});
        mocks.status.mockResolvedValue({ ...READY, enabled: false, public_key: null });
        const second = render(<PushNotifications />);
        await waitFor(() => expect(second.container).toBeEmptyDOMElement());
    });

    it('enables this device: asks permission, subscribes with the VAPID key and registers', async () => {
        const { pushManager } = setBrowser({});
        render(<PushNotifications />);
        fireEvent.click(await screen.findByRole('button', { name: 'Activar avisos en este dispositivo' }));
        // Tras el alta, la siguiente lectura de estado ya ve el dispositivo
        // (el servidor hace commit antes de responder): la autocuración no
        // repite el registro.
        mocks.status.mockResolvedValue({ ...READY, devices: 1 });
        await waitFor(() => expect(mocks.register).toHaveBeenCalledTimes(1));
        expect(pushManager.subscribe).toHaveBeenCalledWith(expect.objectContaining({ userVisibleOnly: true }));
        expect(mocks.register).toHaveBeenCalledWith({
            endpoint: 'https://fcm.googleapis.com/fcm/send/xyz',
            keys: { p256dh: 'AQID-g', auth: 'AQID-g' },
            user_agent: expect.stringContaining('Chrome'),
        });
        expect(await screen.findByRole('checkbox', { name: PUSH_TYPE_LABELS.macro_event })).not.toBeChecked();
    });

    it('does not register when the user refuses the permission prompt', async () => {
        setBrowser({});
        (Notification.requestPermission as unknown as ReturnType<typeof vi.fn>).mockResolvedValue('denied');
        render(<PushNotifications />);
        fireEvent.click(await screen.findByRole('button', { name: 'Activar avisos en este dispositivo' }));
        expect(await screen.findByTestId('push-denied')).toBeVisible();
        expect(mocks.register).not.toHaveBeenCalled();
    });

    it('shows a retryable error when registering fails', async () => {
        setBrowser({});
        mocks.register.mockRejectedValue(new Error('boom'));
        render(<PushNotifications />);
        fireEvent.click(await screen.findByRole('button', { name: 'Activar avisos en este dispositivo' }));
        expect(await screen.findByRole('alert')).toHaveTextContent('No se pudo activar');
        expect(screen.getByRole('button', { name: 'Activar avisos en este dispositivo' })).toBeEnabled();
    });

    it('toggles an event type and can disable the device', async () => {
        const sub: Sub = { endpoint: 'https://fcm.googleapis.com/fcm/send/xyz', getKey: () => new ArrayBuffer(0), unsubscribe: vi.fn(async () => true) };
        setBrowser({ sub });
        mocks.status.mockResolvedValue({ ...READY, devices: 1 });
        render(<PushNotifications />);
        const box = await screen.findByRole('checkbox', { name: PUSH_TYPE_LABELS.dca_levels });
        await act(async () => fireEvent.click(box));
        expect(mocks.pref).toHaveBeenCalledWith('dca_levels', true);
        fireEvent.click(screen.getByRole('button', { name: 'Desactivar en este dispositivo' }));
        await waitFor(() => expect(mocks.remove).toHaveBeenCalledWith(sub.endpoint));
        expect(sub.unsubscribe).toHaveBeenCalled();
    });

    it('reports failures when saving a type or disabling', async () => {
        const sub: Sub = { endpoint: 'https://fcm.googleapis.com/fcm/send/xyz', getKey: () => new ArrayBuffer(0), unsubscribe: vi.fn(async () => true) };
        setBrowser({ sub });
        mocks.status.mockResolvedValue({ ...READY, devices: 1 });
        mocks.pref.mockRejectedValue(new Error('x'));
        mocks.remove.mockRejectedValue(new Error('x'));
        render(<PushNotifications />);
        fireEvent.click(await screen.findByRole('checkbox', { name: PUSH_TYPE_LABELS.macro_event }));
        expect(await screen.findByRole('alert')).toHaveTextContent('No se pudo guardar');
        fireEvent.click(screen.getByRole('button', { name: 'Desactivar en este dispositivo' }));
        await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('No se pudo desactivar'));
    });

    it('survives a status failure', async () => {
        setBrowser({});
        mocks.status.mockRejectedValue(new Error('offline'));
        render(<PushNotifications />);
        expect(await screen.findByRole('button', { name: 'Activar avisos en este dispositivo' })).toBeDisabled();
    });

    it('decodes base64url VAPID keys', () => {
        expect(Array.from(urlBase64ToBytes('AQID-g'))).toEqual([1, 2, 3, 250]);
    });

    it('re-registers silently when the browser is subscribed but the server has no devices', async () => {
        const sub: Sub = {
            endpoint: 'https://fcm.googleapis.com/fcm/send/xyz',
            getKey: () => new Uint8Array([1, 2, 3, 250]).buffer,
            unsubscribe: vi.fn(async () => true),
        };
        setBrowser({ sub });
        mocks.status.mockResolvedValue({ ...READY, devices: 0 });
        render(<PushNotifications />);
        await waitFor(() => expect(mocks.register).toHaveBeenCalledTimes(1));
        expect(mocks.register).toHaveBeenCalledWith({
            endpoint: 'https://fcm.googleapis.com/fcm/send/xyz',
            keys: { p256dh: 'AQID-g', auth: 'AQID-g' },
            user_agent: expect.stringContaining('Chrome'),
        });
        // La vista sigue mostrando el dispositivo activo, sin error.
        expect(await screen.findByRole('button', { name: 'Desactivar en este dispositivo' })).toBeInTheDocument();
        expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    });

    it('self-heals a forgotten browser even with ANOTHER device registered (endpoint hash)', async () => {
        // El caso que el conteo no curaba: el servidor conoce otro
        // dispositivo (devices: 1) pero no ESTE navegador.
        const sub: Sub = { endpoint: 'https://fcm.googleapis.com/fcm/send/xyz', getKey: () => new Uint8Array([1, 2, 3, 250]).buffer, unsubscribe: vi.fn(async () => true) };
        setBrowser({ sub });
        mocks.status.mockResolvedValue({ ...READY, devices: 1, endpoint_hashes: ['0'.repeat(64)] });
        render(<PushNotifications />);
        await waitFor(() => expect(mocks.register).toHaveBeenCalledTimes(1));
        expect(mocks.register).toHaveBeenCalledWith(expect.objectContaining({ endpoint: 'https://fcm.googleapis.com/fcm/send/xyz' }));
    });

    it('does not re-register when THIS endpoint hash is already on the server', async () => {
        // Hash calculado con node:crypto (implementación independiente de la
        // del componente) para que un fallo en una no tape al otro.
        const { createHash } = await import('node:crypto');
        const digest = createHash('sha256').update('https://fcm.googleapis.com/fcm/send/xyz').digest('hex');
        const sub: Sub = { endpoint: 'https://fcm.googleapis.com/fcm/send/xyz', getKey: () => new ArrayBuffer(0), unsubscribe: vi.fn(async () => true) };
        setBrowser({ sub });
        mocks.status.mockResolvedValue({ ...READY, devices: 1, endpoint_hashes: [digest] });
        render(<PushNotifications />);
        expect(await screen.findByRole('button', { name: 'Desactivar en este dispositivo' })).toBeInTheDocument();
        await waitFor(() => expect(mocks.status).toHaveBeenCalled());
        await new Promise((r) => setTimeout(r, 20));
        expect(mocks.register).not.toHaveBeenCalled();
    });

    it('does not re-register when the server still knows a device', async () => {
        const sub: Sub = { endpoint: 'https://fcm.googleapis.com/fcm/send/xyz', getKey: () => new ArrayBuffer(0), unsubscribe: vi.fn(async () => true) };
        setBrowser({ sub });
        mocks.status.mockResolvedValue({ ...READY, devices: 1 });
        render(<PushNotifications />);
        expect(await screen.findByRole('button', { name: 'Desactivar en este dispositivo' })).toBeInTheDocument();
        await waitFor(() => expect(mocks.status).toHaveBeenCalled());
        expect(mocks.register).not.toHaveBeenCalled();
    });

    it('no habilita preferencias mientras el servidor aún no ha registrado este navegador', async () => {
        const sub: Sub = { endpoint: 'https://push.example.test/device', getKey: () => new ArrayBuffer(8), unsubscribe: vi.fn(async () => true) };
        setBrowser({ sub });
        let finish!: () => void;
        mocks.register.mockReturnValueOnce(new Promise<void>(resolve => { finish = resolve; }));
        render(<PushNotifications />);
        await waitFor(() => expect(mocks.register).toHaveBeenCalledTimes(1));
        expect(screen.queryAllByRole('checkbox')).toHaveLength(0);
        expect(screen.getByRole('status')).toBeVisible();
        await act(async () => finish());
        expect(await screen.findByRole('group')).toBeEnabled();
    });

    it('si falla la reparación no confunde otro dispositivo con este y permite reintentar sin duplicar la suscripción', async () => {
        const sub: Sub = { endpoint: 'https://push.example.test/device', getKey: () => new ArrayBuffer(8), unsubscribe: vi.fn(async () => true) };
        const { pushManager } = setBrowser({ sub });
        mocks.status.mockResolvedValue({ ...READY, devices: 1, endpoint_hashes: ['0'.repeat(64)] });
        mocks.register.mockRejectedValueOnce(new Error('offline'));
        const view = render(<PushNotifications />);
        await waitFor(() => expect(mocks.register).toHaveBeenCalledTimes(1));
        expect(screen.queryAllByRole('checkbox')).toHaveLength(0);
        expect(await screen.findByRole('alert')).toHaveTextContent('No se pudo activar');
        expect(screen.getByRole('button', { name: 'Desactivar en este dispositivo' })).toBeEnabled();

        // Un refresco del panel padre no repite el alta. Solo el usuario la reintenta.
        view.rerender(<PushNotifications refreshSignal={1} />);
        await waitFor(() => expect(mocks.status).toHaveBeenCalledTimes(2));
        expect(mocks.register).toHaveBeenCalledTimes(1);
        const { createHash } = await import('node:crypto');
        const digest = createHash('sha256').update(sub.endpoint).digest('hex');
        mocks.status.mockResolvedValue({ ...READY, devices: 2, endpoint_hashes: ['0'.repeat(64), digest] });
        fireEvent.click(screen.getByRole('button', { name: 'Activar avisos en este dispositivo' }));
        expect(await screen.findByRole('group')).toBeEnabled();
        expect(screen.queryByRole('alert')).toBeNull();
        expect(mocks.register).toHaveBeenCalledTimes(2);
        expect(pushManager.subscribe).not.toHaveBeenCalled();
        expect(mocks.pref).not.toHaveBeenCalled();
    });

    it('no intenta reparar una suscripción si el permiso está bloqueado', async () => {
        const sub: Sub = { endpoint: 'https://push.example.test/device', getKey: () => new ArrayBuffer(8), unsubscribe: vi.fn(async () => true) };
        setBrowser({ sub, permission: 'denied' });
        render(<PushNotifications />);
        expect(await screen.findByTestId('push-denied')).toBeVisible();
        expect(mocks.register).not.toHaveBeenCalled();
    });

    it('no repara en segundo plano si el permiso volvió a estar pendiente', async () => {
        const sub: Sub = { endpoint: 'https://push.example.test/device', getKey: () => new ArrayBuffer(8), unsubscribe: vi.fn(async () => true) };
        setBrowser({ sub, permission: 'default' });
        render(<PushNotifications />);
        expect(await screen.findByRole('button', { name: 'Activar avisos en este dispositivo' })).toBeEnabled();
        expect(mocks.register).not.toHaveBeenCalled();
        expect(Notification.requestPermission).not.toHaveBeenCalled();
    });

    it('sin acceso al estado de baja local no intenta dar de alta en segundo plano', async () => {
        const sub: Sub = { endpoint: 'https://push.example.test/device', getKey: () => new ArrayBuffer(8), unsubscribe: vi.fn(async () => true) };
        setBrowser({ sub });
        vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => { throw new Error('unavailable'); });
        render(<PushNotifications />);
        const button = await screen.findByRole('button', { name: 'Activar avisos en este dispositivo' });
        expect(button).toHaveAccessibleDescription(/No se pudo activar/);
        expect(mocks.register).not.toHaveBeenCalled();
    });

    it('si el navegador rechaza la baja, no vuelve a registrar el dispositivo al refrescar', async () => {
        const sub: Sub = { endpoint: 'https://push.example.test/device', getKey: () => new ArrayBuffer(8), unsubscribe: vi.fn(async () => false) };
        setBrowser({ sub });
        mocks.status.mockResolvedValueOnce({ ...READY, devices: 1 });
        const view = render(<PushNotifications />);
        fireEvent.click(await screen.findByRole('button', { name: 'Desactivar en este dispositivo' }));
        await waitFor(() => expect(sub.unsubscribe).toHaveBeenCalledTimes(1));
        expect(mocks.register).not.toHaveBeenCalled();
        expect(screen.getByRole('alert')).toHaveTextContent('No se pudo desactivar');
        view.rerender(<PushNotifications refreshSignal={1} />);
        await waitFor(() => expect(mocks.status).toHaveBeenCalledTimes(2));
        expect(mocks.register).not.toHaveBeenCalled();
        expect(screen.queryAllByRole('checkbox')).toHaveLength(0);

        view.unmount();
        render(<PushNotifications />);
        expect(await screen.findByRole('alert')).toHaveTextContent('No se pudo desactivar');
        expect(mocks.register).not.toHaveBeenCalled();
        mocks.status.mockResolvedValue({ ...READY, devices: 1 });
        fireEvent.click(screen.getByRole('button', { name: 'Activar avisos en este dispositivo' }));
        expect(await screen.findByRole('group')).toBeEnabled();
        expect(mocks.register).toHaveBeenCalledTimes(1);
        expect(screen.queryByRole('alert')).toBeNull();
    });

    it('si el navegador devuelve false pero la suscripción ya desapareció, termina la baja sin reactivar', async () => {
        const { state } = setBrowser({ permission: 'granted' });
        state.sub = {
            endpoint: 'https://push.example.test/device',
            getKey: () => new ArrayBuffer(8),
            unsubscribe: vi.fn(async () => { state.sub = null; return false; }),
        };
        mocks.status.mockResolvedValueOnce({ ...READY, devices: 1 });
        render(<PushNotifications />);
        fireEvent.click(await screen.findByRole('button', { name: 'Desactivar en este dispositivo' }));
        await waitFor(() => expect(screen.queryByRole('button', { name: 'Desactivar en este dispositivo' })).toBeNull());
        expect(screen.getByRole('button', { name: 'Activar avisos en este dispositivo' })).toBeEnabled();
        expect(mocks.register).not.toHaveBeenCalled();
        expect(screen.queryByRole('alert')).toBeNull();
    });

    it('registers with empty keys if the subscription exposes none (getKey null)', async () => {
        const { pushManager } = setBrowser({});
        pushManager.subscribe.mockResolvedValue({
            endpoint: 'https://fcm.googleapis.com/fcm/send/xyz',
            getKey: () => null as unknown as ArrayBuffer,
            unsubscribe: vi.fn(async () => true),
        });
        render(<PushNotifications />);
        fireEvent.click(await screen.findByRole('button', { name: 'Activar avisos en este dispositivo' }));
        await waitFor(() => expect(mocks.register).toHaveBeenCalledTimes(1));
        expect(mocks.register).toHaveBeenCalledWith(expect.objectContaining({ keys: { p256dh: '', auth: '' } }));
    });

    it('a rejected getRegistration during refresh neither crashes nor enables the device', async () => {
        setBrowser({});
        (navigator.serviceWorker.getRegistration as unknown as ReturnType<typeof vi.fn>).mockRejectedValue(new Error('sw gone'));
        render(<PushNotifications />);
        // Sigue ofreciendo activar (dispositivo desconocido = no registrado), sin alert.
        expect(await screen.findByRole('button', { name: 'Activar avisos en este dispositivo' })).toBeEnabled();
        expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    });

    it('a rejected getSubscription counts as device not registered', async () => {
        const { pushManager } = setBrowser({});
        pushManager.getSubscription.mockRejectedValue(new Error('push gone'));
        render(<PushNotifications />);
        expect(await screen.findByRole('button', { name: 'Activar avisos en este dispositivo' })).toBeEnabled();
        expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    });

    it('dismissing the permission prompt (default) registers nothing and keeps the offer', async () => {
        setBrowser({});
        (Notification.requestPermission as unknown as ReturnType<typeof vi.fn>).mockResolvedValue('default');
        render(<PushNotifications />);
        fireEvent.click(await screen.findByRole('button', { name: 'Activar avisos en este dispositivo' }));
        await waitFor(() =>
            expect(screen.getByRole('button', { name: 'Activar avisos en este dispositivo' })).toBeEnabled(),
        );
        expect(mocks.register).not.toHaveBeenCalled();
        expect(screen.queryByTestId('push-denied')).not.toBeInTheDocument();
    });

    it('disabling with the subscription already gone touches nothing and refreshes', async () => {
        const sub: Sub = { endpoint: 'https://fcm.googleapis.com/fcm/send/xyz', getKey: () => new ArrayBuffer(0), unsubscribe: vi.fn(async () => true) };
        const { state } = setBrowser({ sub });
        mocks.status.mockResolvedValue({ ...READY, devices: 1 });
        render(<PushNotifications />);
        await screen.findByRole('checkbox', { name: PUSH_TYPE_LABELS.macro_event });
        // El navegador perdió la suscripción entre la carga y el clic.
        state.sub = null;
        const statusCalls = mocks.status.mock.calls.length;
        fireEvent.click(screen.getByRole('button', { name: 'Desactivar en este dispositivo' }));
        await waitFor(() => expect(mocks.status.mock.calls.length).toBeGreaterThan(statusCalls));
        expect(mocks.remove).not.toHaveBeenCalled();
        expect(sub.unsubscribe).not.toHaveBeenCalled();
        expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    });

    it('locks the preferences fieldset while a toggle is in flight', async () => {
        const sub: Sub = { endpoint: 'https://fcm.googleapis.com/fcm/send/xyz', getKey: () => new ArrayBuffer(0), unsubscribe: vi.fn(async () => true) };
        setBrowser({ sub });
        mocks.status.mockResolvedValue({ ...READY, devices: 1 });
        let release: () => void = () => {};
        mocks.pref.mockReturnValue(new Promise<void>((resolve) => { release = resolve; }));
        render(<PushNotifications />);
        const box = await screen.findByRole('checkbox', { name: PUSH_TYPE_LABELS.macro_event });
        fireEvent.click(box);
        expect(screen.getByRole('group')).toBeDisabled();
        await act(async () => release());
        await waitFor(() => expect(screen.getByRole('group')).not.toBeDisabled());
    });

    it('renders an unknown event type raw instead of dropping it', async () => {
        const sub: Sub = { endpoint: 'https://fcm.googleapis.com/fcm/send/xyz', getKey: () => new ArrayBuffer(0), unsubscribe: vi.fn(async () => true) };
        setBrowser({ sub });
        mocks.status.mockResolvedValue({
            ...READY,
            devices: 1,
            preferences: [{ event_type: 'tipo_nuevo_2077', enabled: false }],
        });
        render(<PushNotifications />);
        expect(await screen.findByRole('checkbox', { name: 'tipo_nuevo_2077' })).toBeInTheDocument();
    });
});
