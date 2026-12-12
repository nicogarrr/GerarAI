import { act, fireEvent, render, screen } from '@testing-library/react';
import type { AiAvailability } from '@/lib/actions/ai-availability.actions';
import { beforeEach, describe, expect, it, vi } from 'vitest';

// Pausa del Cerebro (ronda A12 en vivo, 11-dic-2026): en pausa el panel no
// añade burbujas con el motivo (el aviso del pie es la única fuente; antes
// el mensaje salía TRES veces a la vez y al maximizar se duplicaba), las
// sugerencias se desactivan con el motivo (antes rellenaban el cuadro pero
// Enviar seguía desactivado) y en la ficha las sugerencias hablan de esa
// empresa (antes no había ninguna contextual).

const pathname = vi.hoisted(() => ({ current: '/portfolio' }));
const avail = vi.hoisted(() => ({
    current: {
        canStart: true,
        refresh: async () => true,
        status: null as AiAvailability | null,
        refreshStatus: undefined as undefined | (() => Promise<{ kind: 'unreachable'; lastBlock: AiAvailability | null } | { kind: 'superseded' } | { kind: 'known'; status: AiAvailability }>),
        failed: false,
        checking: false,
    },
}));
const chatWithPortfolio = vi.hoisted(() => vi.fn());

vi.mock('@/components/ai/AiAvailabilityNotice', () => ({
    useAiAvailability: () => avail.current,
    AiAvailabilityNotice: ({ availability }: { availability: typeof avail.current }) => (
        <div data-testid="ai-notice">{availability?.status?.state ?? (availability?.failed ? 'unknown' : 'checking')}</div>
    ),
}));
vi.mock('next/navigation', () => ({ usePathname: () => pathname.current, useSearchParams: () => new URLSearchParams() }));
vi.mock('@/lib/actions/brain.actions', () => ({ chatWithPortfolio }));
vi.mock('@/lib/research/assistant-actions', () => ({ askResearchAssistantAction: vi.fn() }));
vi.mock('@/lib/actions/knowledge-chat.actions', () => ({ askKnowledge: vi.fn(), askKnowledgeResult: vi.fn() }));
vi.mock('@/components/search/TickerSearchInput', () => ({ TickerSearchInput: () => null }));
vi.mock('@/components/brain/BrainGuideAnswer', () => ({ BrainGuideAnswer: () => <div data-testid="guide-answer" /> }));
vi.mock('@/components/brain/BrainLibraryAnswer', () => ({ BrainLibraryAnswer: () => <div data-testid="library-answer" /> }));
vi.mock('react-markdown', () => ({ default: ({ children }: { children: string }) => <div>{children}</div> }));

import { GlobalBrain } from '@/components/brain/GlobalBrain';

const blockedStatus: AiAvailability = {
    feature: 'chat',
    state: 'paused',
    can_start: false,
    reason: 'quota',
    retry_after_seconds: 28800,
    resets_at: null,
};

async function openPanel() {
    fireEvent.click(screen.getByRole('button', { name: 'Abrir el cerebro' }));
    await screen.findByRole('dialog', { name: 'Cerebro GerarAI' }, { timeout: 10000 });
}

function setBlocked() {
    avail.current = {
        canStart: false,
        refresh: async () => false,
        status: blockedStatus,
        refreshStatus: async () => ({ kind: 'known', status: blockedStatus }),
        failed: false,
        checking: false,
    };
}

beforeEach(() => {
    Element.prototype.scrollTo = vi.fn() as unknown as typeof Element.prototype.scrollTo;
    window.sessionStorage.clear();
    window.localStorage.clear();
    chatWithPortfolio.mockReset();
    chatWithPortfolio.mockResolvedValue({ success: true, message: 'respuesta' });
    pathname.current = '/portfolio';
    avail.current = { canStart: true, refresh: async () => true, refreshStatus: undefined, status: null, failed: false, checking: false };
});

describe('GlobalBrainPanel: pausa única', () => {
    it('en pausa, pulsar una sugerencia no añade ninguna burbuja con el motivo', async () => {
        setBlocked();
        render(<GlobalBrain userId="u1" />);
        await openPanel();
        // El aviso del pie es la única fuente del motivo.
        expect(screen.getByTestId('ai-notice')).toBeInTheDocument();
        await act(async () => {
            fireEvent.click(screen.getByRole('button', { name: '¿Cómo va mi cartera?' }));
        });
        expect(chatWithPortfolio).not.toHaveBeenCalled();
        // Sin burbuja de pausa: el texto del motivo solo existe en el aviso.
        expect(screen.queryByText(/cuota/i)).toBeNull();
    });

    it('en pausa, las sugerencias se desactivan y dicen el motivo', async () => {
        setBlocked();
        render(<GlobalBrain userId="u1" />);
        await openPanel();
        const suggestion = screen.getByRole('button', { name: '¿Cómo va mi cartera?' });
        expect(suggestion).toBeDisabled();
        expect(suggestion.getAttribute('title')).toMatch(/cuota/i);
    });

    it('A17: tras la primera respuesta hay sugerencias de seguimiento y envían', async () => {
        render(<GlobalBrain userId="u1" />);
        await openPanel();
        await act(async () => {
            fireEvent.click(screen.getByRole('button', { name: '¿Cómo va mi cartera?' }));
        });
        // Antes desaparecían (messages.length === 1); ahora guían el seguimiento.
        const followup = await screen.findByRole('button', { name: '¿Qué riesgos ves en lo que acabas de decir?' });
        expect(screen.getByRole('button', { name: '¿Qué datos faltan para estar más seguro?' })).toBeInTheDocument();
        expect(screen.getByRole('button', { name: 'Resume tu respuesta en tres puntos' })).toBeInTheDocument();
        expect(screen.queryByRole('button', { name: '¿Cómo va mi cartera?' })).toBeNull();
        await act(async () => { fireEvent.click(followup); });
        expect(chatWithPortfolio).toHaveBeenCalledTimes(2);
        expect(chatWithPortfolio.mock.calls[1][0]).toBe('¿Qué riesgos ves en lo que acabas de decir?');
    });

    it('en la ficha, las sugerencias hablan de esa empresa', async () => {
        pathname.current = '/research/NVDA';
        render(<GlobalBrain userId="u1" />);
        await openPanel();
        expect(screen.getByRole('button', { name: /tesis de NVDA/i })).toBeInTheDocument();
        expect(screen.getByRole('button', { name: /NVDA.*cara o barata/i })).toBeInTheDocument();
        expect(screen.getByRole('button', { name: /riesgos.*NVDA/i })).toBeInTheDocument();
    });
});
