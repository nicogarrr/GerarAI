import { act, fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

// A21 escritorio: la espera del Cerebro puede llegar a 65 s y antes solo
// había un spinner sin texto visible ni salida. Ahora se ven los segundos
// y «Dejar de esperar» libera el panel descartando la respuesta tardía.

const avail = vi.hoisted(() => ({
    current: { canStart: true, refresh: async () => true },
}));
const chatWithPortfolio = vi.hoisted(() => vi.fn());

vi.mock('@/components/ai/AiAvailabilityNotice', () => ({
    useAiAvailability: () => avail.current,
    AiAvailabilityNotice: () => null,
}));
vi.mock('next/navigation', () => ({ useSearchParams: () => new URLSearchParams(), usePathname: () => '/portfolio' }));
vi.mock('@/lib/actions/brain.actions', () => ({ chatWithPortfolio }));
vi.mock('@/lib/research/assistant-actions', () => ({ askResearchAssistantAction: vi.fn() }));
vi.mock('@/lib/actions/knowledge-chat.actions', () => ({ askKnowledge: vi.fn(), askKnowledgeResult: vi.fn() }));
vi.mock('@/components/search/TickerSearchInput', () => ({ TickerSearchInput: () => null }));
vi.mock('@/components/brain/BrainGuideAnswer', () => ({ BrainGuideAnswer: () => <div data-testid="guide-answer" /> }));
vi.mock('@/components/brain/BrainLibraryAnswer', () => ({ BrainLibraryAnswer: () => <div data-testid="library-answer" /> }));
vi.mock('react-markdown', () => ({ default: ({ children }: { children: string }) => <div>{children}</div> }));

import { GlobalBrain } from '@/components/brain/GlobalBrain';

async function openPanel() {
    fireEvent(window, new CustomEvent('gerarai:open-brain'));
    await screen.findByRole('dialog', { name: 'Cerebro GerarAI' }, { timeout: 10000 });
}

beforeEach(() => {
    Element.prototype.scrollTo = vi.fn() as unknown as typeof Element.prototype.scrollTo;
    window.sessionStorage.clear();
    window.localStorage.clear();
    chatWithPortfolio.mockReset();
    avail.current = { canStart: true, refresh: async () => true };
});

describe('GlobalBrainPanel: espera visible y dejar de esperar', () => {
    it('mientras piensa se ven los segundos y el botón de dejar de esperar', async () => {
        chatWithPortfolio.mockReturnValue(new Promise(() => {}));
        render(<GlobalBrain userId="u1" />);
        await openPanel();
        fireEvent.change(screen.getByLabelText('Pregunta al cerebro'), { target: { value: '¿Cómo va mi cartera?' } });
        await act(async () => {
            fireEvent.click(screen.getByRole('button', { name: 'Enviar pregunta' }));
        });
        expect(screen.getByText(/Escribiendo la respuesta… \d+ s/)).toBeInTheDocument();
        expect(screen.getByRole('button', { name: 'Dejar de esperar' })).toBeInTheDocument();
    });

    it('dejar de esperar libera el panel, devuelve la pregunta y descarta la respuesta tardía', async () => {
        let resolveChat: (value: unknown) => void = () => {};
        chatWithPortfolio.mockReturnValue(new Promise((resolve) => { resolveChat = resolve; }));
        render(<GlobalBrain userId="u1" />);
        await openPanel();
        fireEvent.change(screen.getByLabelText('Pregunta al cerebro'), { target: { value: '¿Cómo va mi cartera?' } });
        await act(async () => {
            fireEvent.click(screen.getByRole('button', { name: 'Enviar pregunta' }));
        });
        await act(async () => {
            fireEvent.click(screen.getByRole('button', { name: 'Dejar de esperar' }));
        });
        expect(screen.getByText(/Has dejado de esperar/)).toBeInTheDocument();
        expect(screen.getByLabelText('Pregunta al cerebro')).toHaveValue('¿Cómo va mi cartera?');
        expect(screen.queryByRole('button', { name: 'Dejar de esperar' })).not.toBeInTheDocument();
        // La respuesta tardía del envío abandonado no se pinta.
        await act(async () => {
            resolveChat({ success: true, message: 'Respuesta tardía que no debe verse' });
        });
        expect(screen.queryByText('Respuesta tardía que no debe verse')).not.toBeInTheDocument();
        expect(JSON.stringify(window.sessionStorage)).not.toContain('Has dejado de esperar');
        chatWithPortfolio.mockResolvedValueOnce({ success: true, message: 'Respuesta nueva', citations: [] });
        fireEvent.click(screen.getByRole('button', { name: 'Enviar pregunta' }));
        expect(await screen.findByText('Respuesta nueva')).toBeInTheDocument();
        expect(chatWithPortfolio.mock.calls[1][3]).toEqual(chatWithPortfolio.mock.calls[0][3]);
        expect(screen.getAllByText('¿Cómo va mi cartera?')).toHaveLength(1);
    });
});
