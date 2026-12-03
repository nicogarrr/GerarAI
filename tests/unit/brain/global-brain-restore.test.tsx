vi.mock('@/components/ai/AiAvailabilityNotice', () => ({
    useAiAvailability: () => ({ canStart: true, refresh: async () => true }),
    AiAvailabilityNotice: () => null,
}));
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('next/navigation', () => ({ usePathname: () => '/portfolio' }));
vi.mock('@/lib/actions/knowledge-chat.actions', () => ({ askKnowledge: vi.fn(), askKnowledgeResult: vi.fn() }));
vi.mock('@/lib/actions/brain.actions', () => ({ chatWithPortfolio: vi.fn() }));
vi.mock('@/lib/research/assistant-actions', () => ({ askResearchAssistantAction: vi.fn() }));
vi.mock('@/components/brain/GlobalBrainPanel', () => ({
    GlobalBrainPanel: (props: {
        messages: { role: string; content: string }[];
        setMessages: (updater: (prev: { role: string; content: string }[]) => { role: string; content: string }[]) => void;
    }) => (
        <div role="dialog" aria-label="Cerebro GerarAI">
            {props.messages.map((m) => m.content).join(' | ')}
            <button
                type="button"
                onClick={() => props.setMessages((prev) => [...prev, { role: 'user', content: 'mensaje nuevo' }])}
            >
                Enviar pregunta
            </button>
        </div>
    ),
}));

import { GlobalBrain } from '@/components/brain/GlobalBrain';
import { brainStorageKey } from '@/lib/brain/conversation';

const KEY = brainStorageKey('u1');

beforeEach(() => {
    Element.prototype.scrollTo = vi.fn() as unknown as typeof Element.prototype.scrollTo;
    window.sessionStorage.clear();
});

describe('GlobalBrain: el historial guardado sobrevive al montaje', () => {
    it('BUG: el saludo inicial NO pisa el historial guardado antes de restaurarlo', async () => {
        window.sessionStorage.setItem(KEY, JSON.stringify([{ role: 'user', content: 'guardado' }]));
        render(<GlobalBrain userId="u1" />);
        // Recién montado, antes del microtask de restauración: en main la
        // primera escritura de persistencia ya ha puesto el saludo encima
        // del historial. Con el fix, el historial sigue intacto.
        expect(window.sessionStorage.getItem(KEY)).toContain('guardado');
        expect(window.sessionStorage.getItem(KEY)).not.toContain('¡Hola!');
        fireEvent.click(screen.getByRole('button', { name: 'Abrir el cerebro' }));
        await screen.findByText('guardado');
    });

    it('sin historial guardado, un mensaje nuevo también se persiste (arranque en frío)', async () => {
        render(<GlobalBrain userId="u1" />);
        fireEvent.click(screen.getByRole('button', { name: 'Abrir el cerebro' }));
        await screen.findByRole('dialog');
        fireEvent.click(screen.getByRole('button', { name: 'Enviar pregunta' }));
        await waitFor(() => expect(window.sessionStorage.getItem(KEY)).toContain('mensaje nuevo'));
    });

    it('tras restaurar, un mensaje nuevo SÍ se persiste', async () => {
        window.sessionStorage.setItem(KEY, JSON.stringify([{ role: 'user', content: 'guardado' }]));
        render(<GlobalBrain userId="u1" />);
        fireEvent.click(screen.getByRole('button', { name: 'Abrir el cerebro' }));
        await screen.findByText(/guardado/);
        fireEvent.click(screen.getByRole('button', { name: 'Enviar pregunta' }));
        await waitFor(() => expect(window.sessionStorage.getItem(KEY)).toContain('mensaje nuevo'));
        expect(window.sessionStorage.getItem(KEY)).toContain('guardado');
    });
});
