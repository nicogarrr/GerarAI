vi.mock('@/components/ai/AiAvailabilityNotice', () => ({
    useAiAvailability: () => ({ canStart: true, refresh: async () => true }),
    AiAvailabilityNotice: () => null,
}));
import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('next/navigation', () => ({ usePathname: () => '/portfolio' }));
vi.mock('@/lib/actions/knowledge-chat.actions', () => ({ askKnowledge: vi.fn(), askKnowledgeResult: vi.fn() }));
vi.mock('@/lib/actions/brain.actions', () => ({ chatWithPortfolio: vi.fn() }));
vi.mock('@/lib/research/assistant-actions', () => ({ askResearchAssistantAction: vi.fn() }));

import { GlobalBrain } from '@/components/brain/GlobalBrain';

beforeEach(() => {
    Element.prototype.scrollTo = vi.fn() as unknown as typeof Element.prototype.scrollTo;
    window.sessionStorage.clear();
});

describe('GlobalBrain: apertura del panel', () => {
    it('pointerdown sobre el botón precarga el chunk; el clic abre el panel', async () => {
        render(<GlobalBrain userId="u1" />);
        const button = screen.getByRole('button', { name: 'Abrir el cerebro' });
        fireEvent.pointerDown(button);
        fireEvent.click(button);
        await screen.findByRole('dialog', { name: 'Cerebro GerarAI' });
    });

    it('focus sobre el botón precarga el chunk; el clic abre el panel', async () => {
        render(<GlobalBrain userId="u1" />);
        const button = screen.getByRole('button', { name: 'Abrir el cerebro' });
        fireEvent.focus(button);
        fireEvent.click(button);
        await screen.findByRole('dialog', { name: 'Cerebro GerarAI' });
    });

    it('mensajes escritos antes de restaurar no se persisten por encima de lo guardado', async () => {
        // restoredRef: la primera escritura a sessionStorage espera a que la
        // restauración haya corrido; si no, un mensaje temprano pisaría el
        // historial guardado antes de leerlo.
        window.sessionStorage.setItem('gerarai:brain:u1', JSON.stringify([{ role: 'user', content: 'guardado' }]));
        render(<GlobalBrain userId="u1" />);
        fireEvent.click(screen.getByRole('button', { name: 'Abrir el cerebro' }));
        await screen.findByText('guardado');
    });
});
