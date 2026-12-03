vi.mock('@/components/ai/AiAvailabilityNotice', () => ({
    useAiAvailability: () => ({ canStart: true, refresh: async () => true }),
    AiAvailabilityNotice: () => null,
}));
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('next/navigation', () => ({ usePathname: () => '/portfolio' }));
vi.mock('@/lib/actions/knowledge-chat.actions', () => ({ askKnowledge: vi.fn(), askKnowledgeResult: vi.fn() }));
vi.mock('@/lib/actions/brain.actions', () => ({ chatWithPortfolio: vi.fn() }));
vi.mock('@/lib/research/assistant-actions', () => ({ askResearchAssistantAction: vi.fn() }));

// Espía de la precarga: la fábrica del módulo diferido corre solo cuando
// alguien importa el chunk. Sin pointerdown/focus, no se importa nada.
const panelLoads = vi.hoisted(() => ({ count: 0 }));
vi.mock('@/components/brain/GlobalBrainPanel', () => {
    panelLoads.count++;
    return {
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
    };
});

import { GlobalBrain } from '@/components/brain/GlobalBrain';
import { brainStorageKey } from '@/lib/brain/conversation';

const KEY = brainStorageKey('u1');

beforeEach(() => {
    vi.resetModules();
    panelLoads.count = 0;
    Element.prototype.scrollTo = vi.fn() as unknown as typeof Element.prototype.scrollTo;
    window.sessionStorage.clear();
});

describe('GlobalBrain: apertura del panel', () => {
    it('pointerdown precarga el chunk ANTES del clic; sin el gesto no se importa', async () => {
        render(<GlobalBrain userId="u1" />);
        expect(panelLoads.count).toBe(0);
        fireEvent.pointerDown(screen.getByRole('button', { name: 'Abrir el cerebro' }));
        await waitFor(() => expect(panelLoads.count).toBe(1));
    });

    it('focus precarga el chunk ANTES del clic; sin el gesto no se importa', async () => {
        render(<GlobalBrain userId="u1" />);
        expect(panelLoads.count).toBe(0);
        const button = screen.getByRole('button', { name: 'Abrir el cerebro' });
        button.focus();
        await waitFor(() => expect(panelLoads.count).toBe(1));
    });

    it('el historial guardado NO se pisa con un array vacío antes de restaurarse', async () => {
        window.sessionStorage.setItem(KEY, JSON.stringify([{ role: 'user', content: 'guardado' }]));
        render(<GlobalBrain userId="u1" />);
        // Recién montado, antes del microtask de restauración: la primera
        // escritura de persistencia espera a restoredRef; sin la guarda,
        // aquí sessionStorage ya tendría un "[]" pisando el historial.
        expect(window.sessionStorage.getItem(KEY)).toContain('guardado');
        fireEvent.click(screen.getByRole('button', { name: 'Abrir el cerebro' }));
        await screen.findByText('guardado');
    });

    it('tras restaurar, un mensaje nuevo SÍ se persiste en sessionStorage', async () => {
        window.sessionStorage.setItem(KEY, JSON.stringify([{ role: 'user', content: 'guardado' }]));
        render(<GlobalBrain userId="u1" />);
        fireEvent.click(screen.getByRole('button', { name: 'Abrir el cerebro' }));
        await screen.findByText(/guardado/);
        fireEvent.click(screen.getByRole('button', { name: 'Enviar pregunta' }));
        // Sin `restoredRef.current = true` la persistencia no escribe nunca.
        await waitFor(() => expect(window.sessionStorage.getItem(KEY)).toContain('mensaje nuevo'));
        expect(window.sessionStorage.getItem(KEY)).toContain('guardado');
    });
});
