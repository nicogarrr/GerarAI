import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import type { AiAvailability } from '@/lib/actions/ai-availability.actions';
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
        status: null as AiAvailability | null,
        refreshStatus: undefined as undefined | (() => Promise<{ kind: 'unreachable'; lastBlock: AiAvailability | null } | { kind: 'superseded' } | { kind: 'known'; status: AiAvailability }>),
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
import { askResearchAssistantAction } from "@/lib/research/assistant-actions";

async function openPanel() {
    fireEvent(window, new CustomEvent('gerarai:open-brain'));
    await screen.findByRole('dialog', { name: 'Cerebro GerarAI' }, { timeout: 10000 });
}

beforeEach(() => {
    Element.prototype.scrollTo = vi.fn() as unknown as typeof Element.prototype.scrollTo;
    window.sessionStorage.clear();
    window.localStorage.clear();
    chatWithPortfolio.mockReset();
    chatWithPortfolio.mockResolvedValue({ success: true, message: 'respuesta' });
    avail.current = { canStart: true, refresh: async () => true, refreshStatus: undefined, status: null, failed: false, checking: false };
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

    it('una pregunta que llega con la apertura (intención de Fuentes) se envía como una sugerencia', async () => {
        render(<GlobalBrain userId="u1" />);
        await act(async () => {
            window.dispatchEvent(new CustomEvent('gerarai:open-brain', { detail: { question: '¿Qué hace AAPL?', send: true } }));
        });
        await screen.findByRole('dialog', { name: 'Cerebro GerarAI' }, { timeout: 10000 });
        await waitFor(() => expect(chatWithPortfolio).toHaveBeenCalled());
        expect(chatWithPortfolio.mock.calls[0][0]).toBe('¿Qué hace AAPL?');
        expect(await screen.findByText('¿Qué hace AAPL?')).toBeInTheDocument();
        expect(screen.getByLabelText('Pregunta al cerebro')).toHaveValue('');
    });

    it('una pregunta sin permiso explícito de envío se conserva como borrador', async () => {
        render(<GlobalBrain userId="u1" />);
        await act(async () => {
            window.dispatchEvent(new CustomEvent('gerarai:open-brain', { detail: { question: 'Borrador de la ruta antigua', ticker: 'AAPL' } }));
        });
        await screen.findByRole('dialog', { name: 'Cerebro GerarAI' }, { timeout: 10000 });
        expect(screen.getByLabelText('Pregunta al cerebro')).toHaveValue('Borrador de la ruta antigua');
        expect(chatWithPortfolio).not.toHaveBeenCalled();
        expect(askResearchAssistantAction).not.toHaveBeenCalled();
    });

    it('sends only the latest explicit ticker handoff after an older preflight settles', async () => {
        let release!: (value: { kind: 'unreachable'; lastBlock: null }) => void;
        const started = new Promise<{ kind: 'unreachable'; lastBlock: null }>((resolve) => { release = resolve; });
        const refresh = vi.fn().mockImplementationOnce(() => started).mockResolvedValue({
            kind: 'known', status: { feature: 'chat', state: 'unverified', can_start: true, reason: 'not_probed' },
        });
        avail.current.refreshStatus = refresh;
        vi.mocked(askResearchAssistantAction).mockResolvedValue({ answer: 'fixture' } as Awaited<ReturnType<typeof askResearchAssistantAction>>);
        render(<GlobalBrain userId="u1" />);
        await openPanel();
        const send = (ticker: string) => window.dispatchEvent(new CustomEvent('gerarai:open-brain', { detail: { ticker, question: `Analiza ${ticker}`, send: true } }));
        await act(async () => { send('AAPL'); });
        await waitFor(() => expect(refresh).toHaveBeenCalledTimes(1));
        await act(async () => { send('MSFT'); });
        expect(askResearchAssistantAction).not.toHaveBeenCalled();
        await act(async () => { release({ kind: 'unreachable', lastBlock: null }); });
        await waitFor(() => expect(askResearchAssistantAction).toHaveBeenCalledTimes(1));
        expect(askResearchAssistantAction).toHaveBeenCalledWith(expect.objectContaining({ ticker: 'MSFT', question: 'Analiza MSFT' }));
        expect(chatWithPortfolio).not.toHaveBeenCalled();
    });


    it.each(['close', 'handoff'] as const)('does not dispatch a manual send when preflight resolves after %s', async change => {
        let release!: (result: { kind: 'known'; status: AiAvailability }) => void;
        const pending = new Promise<{ kind: 'known'; status: AiAvailability }>(resolve => { release = resolve; });
        const available: AiAvailability = { feature: 'chat', state: 'unverified', can_start: true, reason: 'not_probed', retry_after_seconds: null, resets_at: null };
        const refresh = vi.fn().mockReturnValueOnce(pending).mockResolvedValue({ kind: 'known', status: available });
        avail.current.refreshStatus = refresh;
        render(<GlobalBrain userId="u1" />);
        await openPanel();
        const box = screen.getByLabelText('Pregunta al cerebro');
        fireEvent.change(box, { target: { value: 'Primera pregunta sintética' } });
        fireEvent.keyDown(box, { key: 'Enter' });
        expect(refresh).toHaveBeenCalledOnce();
        if (change === 'close') {
            // Native close() flips open before its asynchronous close event.
            (screen.getByRole('dialog') as HTMLDialogElement).close();
        } else {
            fireEvent(window, new CustomEvent('gerarai:open-brain', { detail: { question: 'Borrador nuevo', ticker: 'MSFT' } }));
            expect(screen.getByLabelText('Pregunta al cerebro')).toHaveValue('Borrador nuevo');
        }
        await act(async () => release({ kind: 'known', status: available }));
        expect(chatWithPortfolio).not.toHaveBeenCalled();
        expect(askResearchAssistantAction).not.toHaveBeenCalled();
        expect(screen.queryByText('Primera pregunta sintética')).not.toBeInTheDocument();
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

    it.each([{ isComposing: true }, { keyCode: 229 }])('keeps a composing Enter local, then sends the committed text once (%j)', async native => {
        const refresh = vi.fn().mockResolvedValue({ kind: 'known', status: { feature: 'chat', state: 'unverified', can_start: true, reason: 'not_probed' } });
        avail.current.refreshStatus = refresh;
        render(<GlobalBrain userId="u1" />);
        await openPanel();
        const box = screen.getByLabelText('Pregunta al cerebro');
        fireEvent.change(box, { target: { value: 'かぶ' } });
        const enter = fireEvent.keyDown(box, { key: 'Enter', ...native });
        expect(enter).toBe(true);
        expect(refresh).not.toHaveBeenCalled();
        expect(chatWithPortfolio).not.toHaveBeenCalled();
        expect(box).toHaveValue('かぶ');
        fireEvent.change(box, { target: { value: '株価のリスク' } });
        fireEvent.keyDown(box, { key: 'Enter' });
        await waitFor(() => expect(chatWithPortfolio).toHaveBeenCalledOnce());
        expect(chatWithPortfolio.mock.calls[0][0]).toBe('株価のリスク');
    });

    it('pulsar Enter sin texto no envía nada', async () => {
        render(<GlobalBrain userId="u1" />);
        await openPanel();
        fireEvent.keyDown(screen.getByLabelText('Pregunta al cerebro'), { key: 'Enter' });
        await new Promise((resolve) => setTimeout(resolve, 50));
        expect(chatWithPortfolio).not.toHaveBeenCalled();
    });

    it('si falla la comprobación al enviar, sin bloqueo previo, no gasta cuota ni borra la pregunta', async () => {
        const refresh = vi.fn().mockResolvedValue({ kind: 'unreachable', lastBlock: null });
        avail.current.refreshStatus = refresh;
        render(<GlobalBrain userId="u1" />);
        await openPanel();
        const draft = screen.getByLabelText('Pregunta al cerebro');
        fireEvent.change(draft, { target: { value: 'Riesgos de cartera' } });
        await act(async () => { fireEvent.keyDown(draft, { key: 'Enter' }); });
        expect(refresh).toHaveBeenCalledTimes(1);
        expect(chatWithPortfolio).not.toHaveBeenCalled();
        expect(draft).toHaveValue('Riesgos de cartera');
    });

    it('si falla el envío tras una comprobación válida mantiene el borrador y no duplica el intento', async () => {
        const fresh = vi.fn().mockResolvedValue({
            kind: 'known', status: { feature: 'chat', state: 'unverified', can_start: true, reason: 'not_probed' },
        });
        const legacy = vi.fn();
        avail.current = { ...avail.current, refreshStatus: fresh, refresh: legacy };
        chatWithPortfolio.mockRejectedValue(new Error('offline after send'));
        render(<GlobalBrain userId="u1" />);
        await openPanel();
        const box = screen.getByLabelText('Pregunta al cerebro');
        fireEvent.change(box, { target: { value: '¿Qué riesgos tiene mi cartera?' } });
        expect(screen.getByRole('button', { name: 'Enviar pregunta' })).not.toBeDisabled();
        expect(screen.queryByTestId('ai-notice')).toBeNull();
        fireEvent.keyDown(box, { key: 'Enter' });
        fireEvent.keyDown(box, { key: 'Enter' });
        expect(await screen.findByText(/No se pudo completar la respuesta/)).toBeInTheDocument();
        expect(chatWithPortfolio).toHaveBeenCalledTimes(1);
        expect(box).toHaveValue('¿Qué riesgos tiene mi cartera?');
        expect(fresh).toHaveBeenCalledTimes(1);
        expect(legacy).not.toHaveBeenCalled();
    });

    it.each(['known', 'superseded', 'unreachable'] as const)('no envía tras preflight %s y conserva el borrador', async kind => {
        const block = { feature: 'chat', can_start: false, state: 'paused', reason: 'origin', retry_after_seconds: 60 };
        avail.current.refreshStatus = vi.fn().mockResolvedValue({ kind, status: block, lastBlock: block });
        render(<GlobalBrain userId="u1" />);
        await openPanel();
        const box = screen.getByLabelText('Pregunta al cerebro');
        fireEvent.change(box, { target: { value: 'Borrador de prueba' } });
        await act(async () => { fireEvent.keyDown(box, { key: 'Enter' }); });
        // En pausa no se añade ninguna burbuja con el motivo: el aviso
        // del pie es la única fuente (antes aquí salía la burbuja «El
        // proveedor de IA no responde ahora mismo.»). El aviso del pie
        // solo se pinta cuando canStart es false; aquí el bloqueo lo
        // descubre el preflight en el envío, así que no se exige.
        expect(screen.queryByText('El proveedor de IA no responde ahora mismo.')).toBeNull();
        expect(chatWithPortfolio).not.toHaveBeenCalled();
        expect(box).toHaveValue('Borrador de prueba');
    });

    it('sin disponibilidad el intento de envío explica el motivo en vez de morir en silencio', async () => {
        avail.current = { canStart: false, refresh: async () => false, refreshStatus: undefined, status: null, failed: true, checking: false };
        render(<GlobalBrain userId="u1" />);
        await openPanel();
        const input = screen.getByLabelText('Pregunta al cerebro');
        fireEvent.change(input, { target: { value: 'Pregunta pendiente' } });
        const suggestion = screen.getByRole('button', { name: '¿Cómo va mi cartera?' });
        expect(suggestion).toBeDisabled();
        fireEvent.click(suggestion);
        expect(chatWithPortfolio).not.toHaveBeenCalled();
        expect(screen.getByTestId('ai-notice')).toHaveTextContent('unknown');
        expect(input).toHaveValue('Pregunta pendiente');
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

    it('un bloqueo conocido deshabilita Enviar y explica la causa', async () => {
        avail.current = { ...avail.current, canStart: false, status: { feature: 'chat', can_start: false, state: 'paused', reason: 'origin', retry_after_seconds: 60, resets_at: null } };

        render(<GlobalBrain userId="u1" />);
        await openPanel();
        const send = screen.getByRole('button', { name: /Enviar pregunta/ });
        expect(send).toBeDisabled();
        expect(send.className).toContain('disabled:bg-slate-700');
        expect(send.getAttribute('aria-label')).toContain('El proveedor de IA no responde');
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

it('restaura la traza visible tras desmontar y montar el Cerebro', async () => {
    chatWithPortfolio.mockResolvedValue({
        success: true, message: 'Respuesta con evidencia',
        toolTrace: [{
            tool: 'buscar_biblioteca',
            arguments: { ticker: 'AAPL', api_key: 'fixture-no-guardar', config: { password: 'fixture-anidado' } },
            result: 'Dos fragmentos', status: 'ok',
        }],
    });
    const first = render(<GlobalBrain userId="u1" />);
    await openPanel();
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: '¿Cómo va mi cartera?' })); });
    await screen.findByText('Respuesta con evidencia');
    expect(screen.getByTestId('brain-tool-trace')).toHaveTextContent('buscar_biblioteca');
    const stored = window.sessionStorage.getItem(brainStorageKey('u1'));
    expect(stored).toContain('buscar_biblioteca');
    expect(stored).not.toContain('fixture-no-guardar');
    expect(stored).not.toContain('fixture-anidado');
    first.unmount();
    render(<GlobalBrain userId="u1" />);
    await openPanel();
    const trace = await screen.findByTestId('brain-tool-trace');
    expect(trace).toHaveTextContent('buscar_biblioteca');
    expect(trace).toHaveTextContent('ticker=AAPL');
    expect(trace).toHaveTextContent('Dos fragmentos');
    expect(chatWithPortfolio).toHaveBeenCalledTimes(1);
});
