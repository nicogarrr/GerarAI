// Auditoría #7772: una respuesta tardía sustituye al aviso de timeout.
vi.mock('@/components/ai/AiAvailabilityNotice', () => ({
    useAiAvailability: () => ({ canStart: true, refresh: async () => true }),
    AiAvailabilityNotice: () => null,
}));
import { act } from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('react-markdown', () => ({
    default: ({ children }: { children: string }) => <div data-testid="md">{children}</div>,
}));
vi.mock('next/navigation', () => ({ usePathname: () => '/portfolio', useSearchParams: () => new URLSearchParams() }));
vi.mock('@/lib/actions/knowledge-chat.actions', () => ({ askKnowledge: vi.fn(), askKnowledgeResult: vi.fn() }));
let resolveChat: (v: unknown) => void = () => {};
const chatWithPortfolio = vi.fn(() => new Promise((res) => { resolveChat = res as (v: unknown) => void; }));
vi.mock('@/lib/actions/brain.actions', () => ({ chatWithPortfolio }));
vi.mock('@/lib/research/assistant-actions', () => ({ askResearchAssistantAction: vi.fn() }));

import { GlobalBrain } from '@/components/brain/GlobalBrain';

beforeEach(() => {
    Element.prototype.scrollTo = vi.fn() as unknown as typeof Element.prototype.scrollTo;
    chatWithPortfolio.mockClear();
});
afterEach(() => { vi.useRealTimers(); });

describe('auditoría #7772: respuesta tardía', () => {
    it('si la respuesta llega tras el timeout, sustituye al aviso', async () => {
        window.sessionStorage.clear();
        render(<GlobalBrain userId="u1" />);
        fireEvent(window, new CustomEvent('gerarai:open-brain'));
        await screen.findByRole('dialog', { name: 'Cerebro GerarAI' }, { timeout: 10000 });
        vi.useFakeTimers();
        fireEvent.change(screen.getByLabelText('Pregunta al cerebro'), { target: { value: '¿Cuánto vale mi cartera hoy?' } });
        fireEvent.click(screen.getByRole('button', { name: 'Enviar pregunta' }));
        await act(async () => {});
        await act(async () => { vi.advanceTimersByTime(30_000); });
        expect(screen.getByText('La respuesta está tardando demasiado.')).not.toBeNull();
        await act(async () => { resolveChat({ success: true, message: 'RESPUESTA TARDÍA' }); });
        expect(screen.getByText('RESPUESTA TARDÍA')).not.toBeNull();
        expect(screen.queryByText('La respuesta está tardando demasiado.')).toBeNull();
    });
});
