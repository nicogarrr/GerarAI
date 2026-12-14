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

// Espía de la precarga: la fábrica del módulo diferido corre solo cuando
// alguien importa el chunk. Sin pointerdown, no se importa nada.
const panelLoads = vi.hoisted(() => ({ count: 0 }));
vi.mock('@/components/brain/GlobalBrainPanel', () => {
    panelLoads.count++;
    return { GlobalBrainPanel: () => <div role="dialog" aria-label="Cerebro GerarAI" /> };
});

import { GlobalBrain } from '@/components/brain/GlobalBrain';
import HeaderBrainButton from '@/components/brain/HeaderBrainButton';

beforeEach(() => {
    vi.resetModules();
    panelLoads.count = 0;
    Element.prototype.scrollTo = vi.fn() as unknown as typeof Element.prototype.scrollTo;
    window.sessionStorage.clear();
});

describe('GlobalBrain: precarga del panel al rozar el botón de cabecera', () => {
    it('pointerdown importa el chunk ANTES del clic; sin el gesto no se importa nada', async () => {
        render(<><HeaderBrainButton /><GlobalBrain userId="u1" /></>);
        expect(panelLoads.count).toBe(0);
        fireEvent.pointerDown(screen.getByRole('button', { name: 'Abrir el cerebro' }));
        await waitFor(() => expect(panelLoads.count).toBe(1));
    });

    it('el clic abre el panel aunque no hubiera precarga', async () => {
        render(<><HeaderBrainButton /><GlobalBrain userId="u1" /></>);
        fireEvent.click(screen.getByRole('button', { name: 'Abrir el cerebro' }));
        await screen.findByRole('dialog', { name: 'Cerebro GerarAI' }, { timeout: 10000 });
    });
});
