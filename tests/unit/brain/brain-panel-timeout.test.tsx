// Timeout de espera del Cerebro (auditoría 7, hallazgo 9): la segunda
// pregunta se quedó en "GerarAI está escribiendo la respuesta" más de 45 s
// sin responder. A los 30 s sin contenido el panel debe decirlo y ofrecer
// reintentar la misma pregunta; la primera respuesta rápida no cambia.
vi.mock('@/components/ai/AiAvailabilityNotice', () => ({
    useAiAvailability: () => ({ canStart: true, refresh: async () => true }),
    AiAvailabilityNotice: () => null,
}));
import { act } from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, afterEach, describe, expect, it, vi } from 'vitest';

vi.mock('react-markdown', () => ({
    default: ({ children }: { children: string }) => <div data-testid="md">{children}</div>,
}));
vi.mock('next/navigation', () => ({ usePathname: () => '/portfolio' }));
vi.mock('@/lib/actions/knowledge-chat.actions', () => ({ askKnowledge: vi.fn(), askKnowledgeResult: vi.fn() }));
const chatWithPortfolio = vi.fn(() => new Promise(() => {}));
vi.mock('@/lib/actions/brain.actions', () => ({ chatWithPortfolio }));
vi.mock('@/lib/research/assistant-actions', () => ({ askResearchAssistantAction: vi.fn() }));

import { GlobalBrain } from '@/components/brain/GlobalBrain';
import { brainStorageKey } from '@/lib/brain/conversation';

const QUESTION = '¿Cuánto vale mi cartera hoy?';

async function openPanelAndAsk() {
    window.sessionStorage.clear();
    render(<GlobalBrain userId="u1" />);
    fireEvent.click(screen.getByRole('button', { name: 'Abrir el cerebro' }));
    await screen.findByRole('dialog', { name: 'Cerebro GerarAI' });
    vi.useFakeTimers();
    const box = screen.getByLabelText('Pregunta al cerebro');
    fireEvent.change(box, { target: { value: QUESTION } });
    fireEvent.click(screen.getByRole('button', { name: 'Enviar pregunta' }));
    // handleSend espera a availability.refresh(): vaciar microtareas para
    // que el envío arranque y el temporizador de timeout se arme.
    await act(async () => {});
    expect(screen.getByRole('status')).not.toBeNull();
}

beforeEach(() => {
    Element.prototype.scrollTo = vi.fn() as unknown as typeof Element.prototype.scrollTo;
    chatWithPortfolio.mockClear();
});

afterEach(() => {
    vi.useRealTimers();
});

describe('GlobalBrainPanel: timeout de espera', () => {
    it('a los 30 s sin respuesta muestra el timeout con reintento', async () => {
        await openPanelAndAsk();
        expect(chatWithPortfolio).toHaveBeenCalledTimes(1);

        await act(async () => { vi.advanceTimersByTime(29_000); });
        expect(screen.queryByText('La respuesta está tardando demasiado.')).toBeNull();

        await act(async () => { vi.advanceTimersByTime(1_000); });
        expect(screen.getByText('La respuesta está tardando demasiado.')).not.toBeNull();
        expect(screen.getByRole('button', { name: 'Reintentar' })).not.toBeNull();
        // El "escribiendo" ya no gira: el estado es timeout, no espera.
        expect(screen.queryByRole('status')).toBeNull();
    });

    it('reintentar reenvía la misma pregunta y rearma el temporizador', async () => {
        await openPanelAndAsk();
        await act(async () => { vi.advanceTimersByTime(30_000); });
        expect(screen.getByText('La respuesta está tardando demasiado.')).not.toBeNull();

        fireEvent.click(screen.getByRole('button', { name: 'Reintentar' }));
        await act(async () => {});
        expect(chatWithPortfolio).toHaveBeenCalledTimes(2);
        expect(chatWithPortfolio.mock.calls[1][0]).toBe(QUESTION);
        expect(screen.queryByText('La respuesta está tardando demasiado.')).toBeNull();

        await act(async () => { vi.advanceTimersByTime(30_000); });
        expect(screen.getByText('La respuesta está tardando demasiado.')).not.toBeNull();
    });
});
