import { act, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { TelegramStatus } from '@/lib/actions/telegram.actions';

vi.mock('@/lib/actions/telegram.actions', () => ({
    getTelegramStatus: vi.fn(),
    startTelegramLink: vi.fn(),
    getTelegramLinkStatus: vi.fn(),
    confirmTelegramLink: vi.fn(),
    getTelegramSubscriptions: vi.fn(),
    setTelegramSubscription: vi.fn(),
}));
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

describe('TelegramLinkPanel > «Comprobando…» con fin (auditoría 6, hallazgo 12)', () => {
    beforeEach(() => {
        vi.useFakeTimers();
        panel.fetchTelegramPanel.mockReset();
    });
    afterEach(() => {
        vi.useRealTimers();
    });

    it('si el estado no responde en 15 s, muestra el error con reintento', async () => {
        panel.fetchTelegramPanel.mockReturnValue(new Promise(() => {}));
        render(<TelegramLinkPanel />);
        expect(screen.getByText('Comprobando el estado de Telegram…')).toBeInTheDocument();
        await act(async () => { vi.advanceTimersByTime(15_000); });
        expect(screen.getByRole('alert')).toHaveTextContent('No se pudo consultar el estado de Telegram.');
        expect(screen.getByRole('button', { name: 'Reintentar' })).toBeInTheDocument();
        expect(screen.queryByText('Comprobando el estado de Telegram…')).not.toBeInTheDocument();
    });

    it('si la respuesta llega después del timeout, se pinta el estado real', async () => {
        let resolvePanel!: (value: { status: TelegramStatus; subscriptions: [] }) => void;
        panel.fetchTelegramPanel.mockReturnValue(
            new Promise((resolve) => { resolvePanel = resolve; }),
        );
        render(<TelegramLinkPanel />);
        await act(async () => { vi.advanceTimersByTime(15_000); });
        expect(screen.getByRole('button', { name: 'Reintentar' })).toBeInTheDocument();
        await act(async () => { resolvePanel({ status: configured, subscriptions: [] }); });
        expect(await screen.findByRole('button', { name: 'Conectar Telegram' })).toBeInTheDocument();
        expect(screen.queryByRole('button', { name: 'Reintentar' })).not.toBeInTheDocument();
    });
});
