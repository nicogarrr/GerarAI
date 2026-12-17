import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { TelegramLinkStart, TelegramStatus } from '@/lib/actions/telegram.actions';

const api = vi.hoisted(() => ({
    getTelegramStatus: vi.fn(),
    startTelegramLink: vi.fn(),
    getTelegramLinkStatus: vi.fn(),
    confirmTelegramLink: vi.fn(),
    getTelegramSubscriptions: vi.fn(),
    getTelegramPreferences: vi.fn(),
    setTelegramPreferences: vi.fn(),
    setTelegramSubscription: vi.fn(),
    unlinkTelegram: vi.fn(),
}));
vi.mock('@/lib/actions/telegram.actions', () => api);
const panel = vi.hoisted(() => ({ fetchTelegramPanel: vi.fn() }));
vi.mock('@/lib/settings/telegram-panel-fetch', () => panel);

import TelegramLinkPanel from '@/components/settings/TelegramLinkPanel';

const configured: TelegramStatus = {
    enabled: true,
    has_bot_token: true,
    has_chat_id: true,
    configured: true,
    bot_username: 'GerarAI_bot',
};

const link: TelegramLinkStart = {
    challenge_id: 7,
    command: '/link token-de-prueba',
    expires_at: '2099-01-01T00:00:00+00:00',
};

const writeText = vi.hoisted(() => vi.fn());

beforeEach(() => {
    for (const fn of Object.values(api)) fn.mockReset();
    panel.fetchTelegramPanel.mockReset();
    writeText.mockReset();
    Object.defineProperty(navigator, 'clipboard', {
        configurable: true,
        value: { writeText },
    });
    panel.fetchTelegramPanel.mockResolvedValue({ status: configured, subscriptions: [] });
    api.startTelegramLink.mockResolvedValue({ ok: true, link });
    api.getTelegramLinkStatus.mockResolvedValue({ chat_id: null, confirmed: false });
    api.confirmTelegramLink.mockResolvedValue({
        ok: true,
        link: { chat_id: '123456', verified: true },
    });
    api.getTelegramSubscriptions.mockResolvedValue([]);
    api.getTelegramPreferences.mockResolvedValue({ quiet_start: null, quiet_end: null, max_per_hour: 20 });
    api.setTelegramPreferences.mockResolvedValue({ quiet_start: null, quiet_end: null, max_per_hour: 20 });
    api.unlinkTelegram.mockResolvedValue({ linked: false, unlinked: true });
    api.setTelegramSubscription.mockResolvedValue({
        event_type: 'price_alert',
        enabled: true,
        chat_id: '123456',
    });
});

describe('TelegramLinkPanel', () => {
    it('sin configurar avisa del servidor y no afirma que Telegram esté conectado', async () => {
        panel.fetchTelegramPanel.mockResolvedValue({
            status: {
                enabled: false,
                has_bot_token: false,
                has_chat_id: false,
                configured: false,
                bot_username: null,
            },
            subscriptions: [],
        });

        render(<TelegramLinkPanel />);

        expect(await screen.findByText(/no está activo en el servidor/)).toBeInTheDocument();
        expect(screen.queryByText(/Telegram vinculado/)).not.toBeInTheDocument();
        expect(screen.getByRole('button', { name: 'Conectar Telegram' })).toBeInTheDocument();
    });

    it('inicia el enlace y muestra el comando con los atajos para copiarlo y abrir el bot', async () => {
        render(<TelegramLinkPanel />);

        fireEvent.click(await screen.findByRole('button', { name: 'Conectar Telegram' }));

        expect(await screen.findByText('/link token-de-prueba')).toBeInTheDocument();
        expect(api.startTelegramLink).toHaveBeenCalledTimes(1);
        expect(screen.getByRole('button', { name: 'Copiar comando' })).toBeInTheDocument();
        expect(screen.getByRole('link', { name: 'Abrir Telegram' })).toHaveAttribute(
            'href',
            'https://t.me/GerarAI_bot',
        );
        expect(screen.getByText(/Esperando a que el bot reciba el comando/)).toBeInTheDocument();
    });

    it('copia el comando y confirma el enlace cuando el bot ya recibió el chat', async () => {
        api.getTelegramLinkStatus.mockResolvedValue({ chat_id: '123456', confirmed: false });
        render(<TelegramLinkPanel />);

        fireEvent.click(await screen.findByRole('button', { name: 'Conectar Telegram' }));
        await screen.findByText('/link token-de-prueba');

        fireEvent.click(screen.getByRole('button', { name: 'Copiar comando' }));
        await waitFor(() => expect(writeText).toHaveBeenCalledWith('/link token-de-prueba'));
        expect(await screen.findByText('Comando copiado')).toBeInTheDocument();

        fireEvent.click(await screen.findByRole('button', { name: 'Confirmar enlace' }));
        expect(await screen.findByText(/Telegram vinculado/)).toBeInTheDocument();
        expect(api.confirmTelegramLink).toHaveBeenCalledWith(7, '123456');
    });

    it('sin nombre de bot no pinta el enlace a t.me/ y muestra «bot no configurado» con reintento', async () => {
        panel.fetchTelegramPanel.mockResolvedValue({ status: { ...configured, bot_username: null }, subscriptions: [] });
        render(<TelegramLinkPanel />);

        fireEvent.click(await screen.findByRole('button', { name: 'Conectar Telegram' }));
        await screen.findByText('/link token-de-prueba');

        expect(screen.queryByRole('link', { name: 'Abrir Telegram' })).not.toBeInTheDocument();
        expect(screen.getByText(/no ha configurado el nombre del bot/)).toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: 'Reintentar' }));
        await waitFor(() => expect(panel.fetchTelegramPanel).toHaveBeenCalledTimes(2));
    });

    it('muestra la caducidad y ofrece generar otro código', async () => {
        api.startTelegramLink.mockResolvedValue({
            ok: true,
            link: { ...link, expires_at: '2020-01-01T00:00:00+00:00' },
        });
        render(<TelegramLinkPanel />);

        fireEvent.click(await screen.findByRole('button', { name: 'Conectar Telegram' }));

        expect(await screen.findByText('El código ha caducado. Genera uno nuevo.')).toBeInTheDocument();
        expect(screen.getByRole('button', { name: 'Generar un código nuevo' })).toBeInTheDocument();
        expect(api.getTelegramLinkStatus).not.toHaveBeenCalled();
    });

    it('visible error si no se puede consultar el estado, con reintento', async () => {
        panel.fetchTelegramPanel
            .mockRejectedValueOnce(new Error('offline'))
            .mockResolvedValueOnce({ status: configured, subscriptions: [] });
        render(<TelegramLinkPanel />);

        expect(await screen.findByRole('alert')).toHaveTextContent(
            'No se pudo consultar el estado de Telegram.',
        );
        fireEvent.click(screen.getByRole('button', { name: 'Reintentar' }));
        expect(await screen.findByRole('button', { name: 'Conectar Telegram' })).toBeInTheDocument();
        expect(panel.fetchTelegramPanel).toHaveBeenCalledTimes(2);
        expect(screen.getByRole('region', { name: 'Vinculación de Telegram' })).toHaveFocus();
        expect(api.startTelegramLink).not.toHaveBeenCalled();
    });

    it('si el reintento vuelve a fallar, permite repetirlo con el teclado', async () => {
        panel.fetchTelegramPanel.mockRejectedValue(new Error('503'));
        render(<TelegramLinkPanel />);
        const retry = await screen.findByRole('button', { name: 'Reintentar' });
        retry.focus();
        fireEvent.click(retry);
        expect(screen.getByRole('status')).toHaveTextContent('Comprobando el estado de Telegram');
        expect(await screen.findByRole('button', { name: 'Reintentar' })).toHaveFocus();
        expect(panel.fetchTelegramPanel).toHaveBeenCalledTimes(2);
        expect(api.startTelegramLink).not.toHaveBeenCalled();
    });

    it.each(['recupera', 'falla'])('no roba el foco de otra sección si el reintento %s', async (outcome) => {
        let finish!: () => void;
        panel.fetchTelegramPanel.mockRejectedValueOnce(new Error('503')).mockReturnValueOnce(
            new Promise((resolve, reject) => {
                finish = () => outcome === 'recupera'
                    ? resolve({ status: configured, subscriptions: [] })
                    : reject(new Error('503'));
            }),
        );
        render(<><TelegramLinkPanel /><button type="button">Fuentes</button></>);
        fireEvent.click(await screen.findByRole('button', { name: 'Reintentar' }));
        const outside = screen.getByRole('button', { name: 'Fuentes' });
        outside.focus();
        await act(async () => { finish(); });
        expect(screen.getByRole('button', { name: outcome === 'recupera' ? 'Conectar Telegram' : 'Reintentar' })).toBeVisible();
        expect(outside).toHaveFocus();
        expect(api.startTelegramLink).not.toHaveBeenCalled();
    });

    it('visible error si no se puede iniciar el enlace', async () => {
        api.startTelegramLink.mockResolvedValue({ ok: false, reason: 'error' });
        render(<TelegramLinkPanel />);

        fireEvent.click(await screen.findByRole('button', { name: 'Conectar Telegram' }));

        expect(await screen.findByRole('alert')).toHaveTextContent(
            'No se pudo iniciar la vinculación. Inténtalo de nuevo.',
        );
        expect(screen.queryByText('/link token-de-prueba')).not.toBeInTheDocument();
    });

    it('un fallo al sondear el enlace se muestra sin borrar el comando', async () => {
        api.getTelegramLinkStatus.mockRejectedValue(new Error('offline'));
        render(<TelegramLinkPanel />);

        fireEvent.click(await screen.findByRole('button', { name: 'Conectar Telegram' }));

        expect(await screen.findByRole('alert')).toHaveTextContent(
            'No se pudo comprobar el enlace. Seguimos intentándolo.',
        );
        expect(screen.getByText('/link token-de-prueba')).toBeInTheDocument();
    });

    it('si el servidor sigue sin configurar, confirma el chat sin prometer envíos', async () => {
        panel.fetchTelegramPanel.mockResolvedValue({
            status: {
                ...configured,
                enabled: false,
                has_bot_token: false,
                has_chat_id: false,
                configured: false,
            },
            subscriptions: [],
        });
        api.getTelegramLinkStatus.mockResolvedValue({ chat_id: '123456', confirmed: false });
        render(<TelegramLinkPanel />);

        fireEvent.click(await screen.findByRole('button', { name: 'Conectar Telegram' }));
        fireEvent.click(await screen.findByRole('button', { name: 'Confirmar enlace' }));

        expect(await screen.findByText(/Chat vinculado, pero el canal de Telegram sigue desactivado/)).toBeInTheDocument();
        expect(screen.queryByText(/Telegram vinculado\. Los avisos activos/)).not.toBeInTheDocument();
    });

    it('un chat que no coincide no se confirma y se avisa', async () => {
        api.getTelegramLinkStatus.mockResolvedValue({ chat_id: '123456', confirmed: false });
        api.confirmTelegramLink.mockResolvedValue({ ok: false, reason: 'mismatch' });
        render(<TelegramLinkPanel />);

        fireEvent.click(await screen.findByRole('button', { name: 'Conectar Telegram' }));
        fireEvent.click(await screen.findByRole('button', { name: 'Confirmar enlace' }));

        expect(await screen.findByRole('alert')).toHaveTextContent(
            'El chat no coincide con la prueba del bot. Vuelve a conectar para generar otro código.',
        );
        expect(screen.queryByText(/Telegram vinculado/)).not.toBeInTheDocument();
        expect(screen.getByRole('button', { name: 'Conectar Telegram' })).toBeInTheDocument();
    });

    it('mantiene 44px mínimos en todos los controles del flujo (móvil 375px)', async () => {
        render(<TelegramLinkPanel />);

        const connect = await screen.findByRole('button', { name: 'Conectar Telegram' });
        expect(connect.className.split(/\s+/)).toContain('min-h-11');

        fireEvent.click(connect);
        await screen.findByText('/link token-de-prueba');

        for (const el of [...screen.getAllByRole('button'), ...screen.getAllByRole('link')]) {
            expect(
                el.className.split(/\s+/),
                `control sin 44px: ${el.textContent}`,
            ).toContain('min-h-11');
        }
        expect(screen.getByRole('button', { name: 'Copiar comando' })).toBeInTheDocument();
        expect(screen.getByRole('link', { name: 'Abrir Telegram' })).toBeInTheDocument();
    });

    it('el botón de reintento tras fallo de estado mantiene 44px', async () => {
        panel.fetchTelegramPanel.mockRejectedValue(new Error('offline'));
        render(<TelegramLinkPanel />);

        const retry = await screen.findByRole('button', { name: 'Reintentar' });
        expect(retry.className.split(/\s+/)).toContain('min-h-11');
    });

    it('el botón Confirmar enlace (fase found) mantiene 44px', async () => {
        api.getTelegramLinkStatus.mockResolvedValue({ chat_id: '123456', confirmed: false });
        render(<TelegramLinkPanel />);

        fireEvent.click(await screen.findByRole('button', { name: 'Conectar Telegram' }));

        const confirm = await screen.findByRole('button', { name: 'Confirmar enlace' });
        expect(confirm.className.split(/\s+/)).toContain('min-h-11');
    });

    it('si fallan las suscripciones pero hay chat, Desvincular y Cambiar chat no desaparecen', async () => {
        panel.fetchTelegramPanel.mockResolvedValue({ status: configured, subscriptions: null });
        render(<TelegramLinkPanel />);

        expect(await screen.findByText(/Telegram vinculado/)).toBeInTheDocument();
        expect(screen.getByRole('alert')).toHaveTextContent(
            'No se pudieron cargar las preferencias de Telegram.',
        );
        expect(screen.getByRole('button', { name: 'Cambiar chat' })).toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: 'Desvincular Telegram' }));
        await waitFor(() => expect(api.unlinkTelegram).toHaveBeenCalledTimes(1));
        expect(await screen.findByRole('button', { name: 'Conectar Telegram' })).toBeInTheDocument();
    });

    it('al montar con chat ya vinculado muestra estado conectado y toggles sin activar nada por defecto', async () => {
        panel.fetchTelegramPanel.mockResolvedValue({
            status: configured,
            subscriptions: [
                { event_type: 'thesis_broken', enabled: false, chat_id: '123456' },
                { event_type: 'price_alert', enabled: false, chat_id: '123456' },
            ],
        });
        render(<TelegramLinkPanel />);

        expect(await screen.findByText(/Telegram vinculado/)).toBeInTheDocument();
        expect(screen.queryByRole('button', { name: 'Conectar Telegram' })).not.toBeInTheDocument();
        const checkboxes = screen.getAllByRole('checkbox');
        expect(checkboxes).toHaveLength(2);
        expect(checkboxes.every((box) => !(box as HTMLInputElement).checked)).toBe(true);

        fireEvent.click(checkboxes[1]);
        await waitFor(() =>
            expect(api.setTelegramSubscription).toHaveBeenCalledWith('price_alert', true, '123456'),
        );
    });
});
