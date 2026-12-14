// Timeout de espera del Cerebro: sin respuesta el panel debe decirlo y
// ofrecer reintentar la misma pregunta. A15 flujos: el plazo (65 s) supera
// el presupuesto de servidor del chat (55 s) y de Biblioteca «respuesta»
// (60 s); con 30 s se ofrecía reintentar con la primera pregunta aún viva
// en el backend y el reintento duplicaba la llamada LLM.
vi.mock('@/components/ai/AiAvailabilityNotice', () => ({
    useAiAvailability: () => ({ canStart: true, refresh: async () => true }),
    AiAvailabilityNotice: () => null,
}));
import { act, fireEvent, render, screen } from '@testing-library/react';
import { beforeAll, beforeEach, afterEach, describe, expect, it, vi } from 'vitest';

vi.mock('react-markdown', () => ({
    default: ({ children }: { children: string }) => <div data-testid="md">{children}</div>,
}));
vi.mock('next/navigation', () => ({ usePathname: () => '/portfolio', useSearchParams: () => new URLSearchParams() }));
vi.mock('@/lib/actions/knowledge-chat.actions', () => ({ askKnowledge: vi.fn(), askKnowledgeResult: vi.fn() }));
const chatWithPortfolio = vi.fn((..._args: unknown[]) => new Promise<never>(() => {}));
vi.mock('@/lib/actions/brain.actions', () => ({ chatWithPortfolio }));
vi.mock('@/lib/research/assistant-actions', () => ({ askResearchAssistantAction: vi.fn() }));

import { GlobalBrain } from '@/components/brain/GlobalBrain';

const QUESTION = '¿Cuánto vale mi cartera hoy?';

async function openPanelAndAsk() {
    window.sessionStorage.clear();
    render(<GlobalBrain userId="u1" />);
    fireEvent(window, new CustomEvent('gerarai:open-brain'));
    // El panel es lazy y se precarga en beforeAll: sin eso, en frio el
    // import dinamico supera cualquier timeout razonable en VM cargada
    // (A16: 1 s no bastaba; ronda 6: 10 s tampoco; A17: ni 20 s, 21,6 s
    // el primer test). Precargar el modulo ataca la causa, no el reloj:
    // findByRole vuelve a su espera normal y un cuelgue real sigue rojo.
    await screen.findByRole('dialog', { name: 'Cerebro GerarAI' }, { timeout: 10000 });
    vi.useFakeTimers();
    const box = screen.getByLabelText('Pregunta al cerebro');
    fireEvent.change(box, { target: { value: QUESTION } });
    fireEvent.click(screen.getByRole('button', { name: 'Enviar pregunta' }));
    // handleSend espera a availability.refresh(): vaciar microtareas para
    // que el envío arranque y el temporizador de timeout se arme.
    await act(async () => {});
    // El indicador de «escribiendo» se localiza por su texto sr-only: el
    // panel tiene otra región role="status" estable siempre montada.
    expect(screen.getByText('GerarAI está escribiendo la respuesta.')).not.toBeNull();
}

// Techo propio del hook: transformar el panel en frio supera los 10 s por
// defecto del hook en VM cargada (A17); se paga una vez, no por asercion.
beforeAll(async () => {
    await import('@/components/brain/GlobalBrainPanel');
}, 60_000);

beforeEach(() => {
    Element.prototype.scrollTo = vi.fn() as unknown as typeof Element.prototype.scrollTo;
    chatWithPortfolio.mockClear();
});

afterEach(() => {
    vi.useRealTimers();
});

describe('GlobalBrainPanel: timeout de espera', () => {
    it('a los 65 s sin respuesta muestra el timeout con reintento', { timeout: 30_000 }, async () => {
        await openPanelAndAsk();
        expect(chatWithPortfolio).toHaveBeenCalledTimes(1);

        await act(async () => { vi.advanceTimersByTime(64_000); });
        expect(screen.queryByText('La respuesta está tardando demasiado.')).toBeNull();

        await act(async () => { vi.advanceTimersByTime(1_000); });
        expect(screen.getByText('La respuesta está tardando demasiado.')).not.toBeNull();
        expect(screen.getByRole('button', { name: 'Reintentar' })).not.toBeNull();
        // El "escribiendo" ya no gira: el estado es timeout, no espera.
        expect(screen.queryByText('GerarAI está escribiendo la respuesta.')).toBeNull();
    });

    it('reintentar reenvía la misma pregunta y rearma el temporizador', { timeout: 30_000 }, async () => {
        await openPanelAndAsk();
        await act(async () => { vi.advanceTimersByTime(65_000); });
        expect(screen.getByText('La respuesta está tardando demasiado.')).not.toBeNull();

        fireEvent.click(screen.getByRole('button', { name: 'Reintentar' }));
        await act(async () => {});
        expect(chatWithPortfolio).toHaveBeenCalledTimes(2);
        expect(chatWithPortfolio.mock.calls[1][0]).toBe(QUESTION);
        expect(chatWithPortfolio.mock.calls[1][3]).toEqual(chatWithPortfolio.mock.calls[0][3]);
        expect(screen.getAllByText(QUESTION)).toHaveLength(1);
        expect(screen.queryByText('La respuesta está tardando demasiado.')).toBeNull();

        await act(async () => { vi.advanceTimersByTime(65_000); });
        expect(screen.getByText('La respuesta está tardando demasiado.')).not.toBeNull();
    });
});
