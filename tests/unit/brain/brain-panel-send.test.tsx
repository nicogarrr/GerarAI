import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

// Envío del Cerebro (auditoría 6, hallazgo 2): la sugerencia envía al
// pulsarla (no solo rellena), Enter envía siempre que hay texto, el botón
// deshabilitado se ve deshabilitado y dice por qué, y sin disponibilidad el
// panel lo dice en vez de dejar un botón muerto. No toca la lógica del
// motor, los flags ni el historial (eso es la #7763).

const avail = vi.hoisted(() => ({
    current: {
        canStart: true,
        refresh: async () => true,
        status: null as { state: string } | null,
        failed: false,
        checking: false,
    },
}));
const chatWithPortfolio = vi.hoisted(() => vi.fn());

vi.mock('@/components/ai/AiAvailabilityNotice', () => ({
    useAiAvailability: () => avail.current,
    // El cartel real muestra el motivo con sus textos; aquí basta exponer
    // que el panel lo pinta cuando el envío está bloqueado.
    AiAvailabilityNotice: ({ availability }: { availability: typeof avail.current }) => (
        <div data-testid="ai-notice">{availability?.status?.state ?? (availability?.failed ? 'unknown' : 'checking')}</div>
    ),
}));
vi.mock('next/navigation', () => ({ usePathname: () => '/portfolio', useSearchParams: () => new URLSearchParams() }));
vi.mock('@/lib/actions/brain.actions', () => ({ chatWithPortfolio }));
vi.mock('@/lib/research/assistant-actions', () => ({ askResearchAssistantAction: vi.fn() }));
vi.mock('@/lib/actions/knowledge-chat.actions', () => ({ askKnowledge: vi.fn(), askKnowledgeResult: vi.fn() }));
vi.mock('@/components/search/TickerSearchInput', () => ({ TickerSearchInput: () => null }));
vi.mock('@/components/brain/BrainGuideAnswer', () => ({ BrainGuideAnswer: () => <div data-testid="guide-answer" /> }));
vi.mock('@/components/brain/BrainLibraryAnswer', () => ({ BrainLibraryAnswer: () => <div data-testid="library-answer" /> }));
vi.mock('react-markdown', () => ({ default: ({ children }: { children: string }) => <div>{children}</div> }));

import { GlobalBrain } from '@/components/brain/GlobalBrain';
import { brainStorageKey } from '@/lib/brain/conversation';

async function openPanel() {
    fireEvent.click(screen.getByRole('button', { name: 'Abrir el cerebro' }));
    await screen.findByRole('dialog', { name: 'Cerebro GerarAI' }, { timeout: 10000 });
}

beforeEach(() => {
    Element.prototype.scrollTo = vi.fn() as unknown as typeof Element.prototype.scrollTo;
    window.sessionStorage.clear();
    window.localStorage.clear();
    chatWithPortfolio.mockReset();
    chatWithPortfolio.mockResolvedValue({ success: true, message: 'respuesta' });
    avail.current = { canStart: true, refresh: async () => true, status: null, failed: false, checking: false };
});

describe('GlobalBrainPanel: envío de preguntas', () => {
    it('la sugerencia envía directamente al pulsarla, no solo rellena', async () => {
        render(<GlobalBrain userId="u1" />);
        await openPanel();
        await act(async () => {
            fireEvent.click(screen.getByRole('button', { name: '¿Cómo va mi cartera?' }));
        });
        await waitFor(() => expect(chatWithPortfolio).toHaveBeenCalled());
        expect(chatWithPortfolio.mock.calls[0][0]).toBe('¿Cómo va mi cartera?');
        expect(await screen.findByText('¿Cómo va mi cartera?')).toBeInTheDocument();
        expect(screen.getByLabelText('Pregunta al cerebro')).toHaveValue('');
    });

    it('pulsar Enter en el cuadro envía cuando hay texto', async () => {
        render(<GlobalBrain userId="u1" />);
        await openPanel();
        const box = screen.getByLabelText('Pregunta al cerebro');
        fireEvent.change(box, { target: { value: '¿Qué riesgos tiene mi cartera?' } });
        fireEvent.keyDown(box, { key: 'Enter' });
        await waitFor(() => expect(chatWithPortfolio).toHaveBeenCalled());
        expect(chatWithPortfolio.mock.calls[0][0]).toBe('¿Qué riesgos tiene mi cartera?');
    });

    it('pulsar Enter sin texto no envía nada', async () => {
        render(<GlobalBrain userId="u1" />);
        await openPanel();
        fireEvent.keyDown(screen.getByLabelText('Pregunta al cerebro'), { key: 'Enter' });
        await new Promise((resolve) => setTimeout(resolve, 50));
        expect(chatWithPortfolio).not.toHaveBeenCalled();
    });

    it('sin disponibilidad el intento de envío explica el motivo en vez de morir en silencio', async () => {
        avail.current = { canStart: false, refresh: async () => false, status: null, failed: true, checking: false };
        render(<GlobalBrain userId="u1" />);
        await openPanel();
        await act(async () => {
            fireEvent.click(screen.getByRole('button', { name: '¿Cómo va mi cartera?' }));
        });
        expect(chatWithPortfolio).not.toHaveBeenCalled();
        expect(await screen.findByText('No se ha podido comprobar la IA. No se ha enviado ninguna consulta.')).toBeInTheDocument();
    });
});

describe('GlobalBrainPanel: botón de envío deshabilitado', () => {
    it('sin texto se ve deshabilitado y dice por qué', async () => {
        render(<GlobalBrain userId="u1" />);
        await openPanel();
        const send = screen.getByRole('button', { name: /Enviar pregunta/ });
        expect(send).toBeDisabled();
        expect(send.className).toContain('disabled:bg-slate-700');
        expect(send.getAttribute('title')).toBe('Escribe una pregunta para enviarla.');
        expect(send.getAttribute('aria-label')).toContain('Escribe una pregunta para enviarla.');
    });

    it('sin disponibilidad se ve deshabilitado, dice por qué y el panel muestra el aviso', async () => {
        avail.current = { canStart: false, refresh: async () => false, status: null, failed: true, checking: false };
        render(<GlobalBrain userId="u1" />);
        await openPanel();
        const send = screen.getByRole('button', { name: /Enviar pregunta/ });
        expect(send).toBeDisabled();
        expect(send.className).toContain('disabled:bg-slate-700');
        expect(send.getAttribute('aria-label')).toContain('No se ha podido comprobar la IA.');
        expect(screen.getByTestId('ai-notice')).toBeInTheDocument();
    });

    it('con disponibilidad y texto el botón está activo y sin aviso', async () => {
        render(<GlobalBrain userId="u1" />);
        await openPanel();
        fireEvent.change(screen.getByLabelText('Pregunta al cerebro'), { target: { value: 'hola' } });
        const send = screen.getByRole('button', { name: 'Enviar pregunta' });
        expect(send).not.toBeDisabled();
        expect(send.getAttribute('title')).toBeNull();
        expect(screen.queryByTestId('ai-notice')).toBeNull();
    });
});

describe('GlobalBrainPanel: burbuja del asistente sin texto', () => {
    it('un mensaje del asistente sin texto no dibuja una burbuja vacía', async () => {
        window.sessionStorage.setItem(brainStorageKey('u1'), JSON.stringify([
            { role: 'user', content: 'hola' },
            { role: 'assistant', content: '   ' },
        ]));
        const { container } = render(<GlobalBrain userId="u1" />);
        await openPanel();
        await screen.findByText('hola');
        // La burbuja del asistente es la única con rounded-tl-none sin estar cargando.
        expect(container.querySelector('.rounded-tl-none')).toBeNull();
    });

    it('un mensaje del asistente con texto sí dibuja su burbuja', async () => {
        window.sessionStorage.setItem(brainStorageKey('u1'), JSON.stringify([
            { role: 'user', content: 'hola' },
            { role: 'assistant', content: 'respuesta con texto' },
        ]));
        const { container } = render(<GlobalBrain userId="u1" />);
        await openPanel();
        await screen.findByText('respuesta con texto');
        expect(container.querySelector('.rounded-tl-none')).not.toBeNull();
    });
});
