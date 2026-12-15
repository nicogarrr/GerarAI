import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

// Estados de error del Cerebro (producto, 17-nov-2026): sin cartel fijo,
// el fallo sale como mensaje del asistente dentro de la conversación.
// Estas pruebas fijan ese contrato en los tres modos del panel:
// chat general, guía con ticker y biblioteca.

const avail = vi.hoisted(() => ({
    current: { canStart: true, refresh: async () => true },
}));
const chatWithPortfolio = vi.hoisted(() => vi.fn());
const askResearchAssistantAction = vi.hoisted(() => vi.fn());
const askKnowledgeResult = vi.hoisted(() => vi.fn());

vi.mock('@/components/ai/AiAvailabilityNotice', () => ({
    useAiAvailability: () => avail.current,
    AiAvailabilityNotice: () => null,
}));
vi.mock('next/navigation', () => ({ useSearchParams: () => new URLSearchParams(), usePathname: () => '/portfolio' }));
vi.mock('@/lib/actions/brain.actions', () => ({ chatWithPortfolio }));
vi.mock('@/lib/research/assistant-actions', () => ({ askResearchAssistantAction }));
vi.mock('@/lib/actions/knowledge-chat.actions', () => ({ askKnowledge: vi.fn(), askKnowledgeResult }));
vi.mock('@/components/search/TickerSearchInput', () => ({ TickerSearchInput: () => null }));
vi.mock('@/components/brain/BrainGuideAnswer', () => ({ BrainGuideAnswer: () => <div data-testid="guide-answer" /> }));
vi.mock('@/components/brain/BrainLibraryAnswer', () => ({ BrainLibraryAnswer: () => <div data-testid="library-answer" /> }));
vi.mock('react-markdown', () => ({ default: ({ children }: { children: string }) => <div>{children}</div> }));

import { GlobalBrain } from '@/components/brain/GlobalBrain';
import { LibraryChat } from '@/app/(root)/inversores/_components/LibraryChat';

async function openPanel() {
    fireEvent(window, new CustomEvent('gerarai:open-brain'));
    await screen.findByRole('dialog', { name: 'Cerebro GerarAI' }, { timeout: 10000 });
}

async function send(question: string) {
    fireEvent.change(screen.getByLabelText('Pregunta al cerebro'), { target: { value: question } });
    await act(async () => {
        fireEvent.click(screen.getByRole('button', { name: 'Enviar pregunta' }));
    });
}

beforeEach(() => {
    Element.prototype.scrollTo = vi.fn() as unknown as typeof Element.prototype.scrollTo;
    window.sessionStorage.clear();
    window.localStorage.clear();
    chatWithPortfolio.mockReset();
    askResearchAssistantAction.mockReset();
    askKnowledgeResult.mockReset();
    avail.current = { canStart: true, refresh: async () => true };
});

describe('GlobalBrainPanel: errores del chat general', () => {
    it('respuesta sin éxito muestra el mensaje del backend', async () => {
        chatWithPortfolio.mockResolvedValue({ success: false, message: 'Cerebro en mantenimiento' });
        render(<GlobalBrain userId="u1" />);
        await openPanel();
        await send('¿Cómo va mi cartera?');
        expect(await screen.findByText('Cerebro en mantenimiento')).toBeInTheDocument();
    });

    it('respuesta sin éxito y sin mensaje cae en el error desconocido', async () => {
        chatWithPortfolio.mockResolvedValue({ success: false, message: '' });
        render(<GlobalBrain userId="u1" />);
        await openPanel();
        await send('¿Cómo va mi cartera?');
        expect(await screen.findByText('Lo siento, hubo un error desconocido.')).toBeInTheDocument();
    });

    it('una excepción muestra el aviso de reintento y conserva la pregunta en la conversación', async () => {
        chatWithPortfolio.mockRejectedValue(new Error('red caída'));
        render(<GlobalBrain userId="u1" />);
        await openPanel();
        await send('¿Qué riesgos tiene mi cartera?');
        expect(await screen.findByText('No se pudo completar la respuesta. Si tarda más de lo normal, reinténtalo en unos segundos.')).toBeInTheDocument();
        // La pregunta del usuario queda visible encima del error.
        expect(screen.getByText('¿Qué riesgos tiene mi cartera?')).toBeInTheDocument();
    });

    it('el error ofrece «Reintentar» y reenvía la misma pregunta sin duplicarla', async () => {
        chatWithPortfolio.mockRejectedValueOnce(new Error('red caída'))
            .mockResolvedValueOnce({ success: true, message: 'Respuesta al reintentar', citations: [] });
        render(<GlobalBrain userId="u1" />);
        await openPanel();
        await send('¿Qué riesgos tiene mi cartera?');
        const retry = await screen.findByRole('button', { name: 'Reintentar' });
        await act(async () => { fireEvent.click(retry); });
        expect(await screen.findByText('Respuesta al reintentar')).toBeInTheDocument();
        expect(chatWithPortfolio).toHaveBeenCalledTimes(2);
        expect(chatWithPortfolio.mock.calls[1][0]).toBe('¿Qué riesgos tiene mi cartera?');
        expect(screen.getAllByText('¿Qué riesgos tiene mi cartera?')).toHaveLength(1);
        expect(screen.queryByRole('button', { name: 'Reintentar' })).toBeNull();
    });

    it('recupera la pregunta si el chat devuelve éxito sin respuesta visible, sin reenviar solo', async () => {
        chatWithPortfolio.mockResolvedValueOnce({ success: true, message: '  \n  ', citations: [] })
            .mockResolvedValueOnce({ success: true, message: 'Respuesta comprobada', citations: [] });
        render(<GlobalBrain userId="u1" />);
        await openPanel();
        const question = '¿Qué riesgos tiene mi cartera?';
        await send(question);
        expect(await screen.findByText('No se pudo completar la respuesta. Si tarda más de lo normal, reinténtalo en unos segundos.')).toBeInTheDocument();
        expect(screen.getByLabelText('Pregunta al cerebro')).toHaveValue(question);
        expect(chatWithPortfolio).toHaveBeenCalledTimes(1);
        await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Reintentar' })); });
        expect(await screen.findByText('Respuesta comprobada')).toBeInTheDocument();
        expect(chatWithPortfolio.mock.calls[1][3]).not.toEqual(expect.arrayContaining([{ role: 'user', content: question }]));
        expect(screen.getAllByText(question)).toHaveLength(1);
    });

    it('no trata citas descartadas por el render como respuesta ni pierde el foco al reintentar por teclado', async () => {
        chatWithPortfolio.mockResolvedValueOnce({ success: true, message: '', citations: [null, {}, { document: '   ' }] })
            .mockResolvedValueOnce({ success: true, message: 'Respuesta al reintentar', citations: [] });
        render(<GlobalBrain userId="u1" />);
        await openPanel();
        await send('¿Qué riesgos tiene mi cartera?');
        const retry = await screen.findByRole('button', { name: 'Reintentar' });
        expect(chatWithPortfolio).toHaveBeenCalledTimes(1);
        retry.focus();
        await act(async () => { fireEvent.click(retry, { detail: 0 }); });
        expect(await screen.findByText('Respuesta al reintentar')).toBeInTheDocument();
        expect(screen.getByLabelText('Pregunta al cerebro')).toHaveFocus();
        expect(screen.queryByRole('button', { name: 'Reintentar' })).not.toBeInTheDocument();
        expect(chatWithPortfolio).toHaveBeenCalledTimes(2);
    });

    it('conserva las fuentes de una respuesta sin texto y no ofrece reintento', async () => {
        chatWithPortfolio.mockResolvedValue({ success: true, message: '', citations: [{
            chunk_id: 1, document: 'Carta de prueba', locator: 'knowledge_chunk:1',
            source_type: 'knowledge_chunk', url: null, page: null,
        }] });
        render(<GlobalBrain userId="u1" />);
        await openPanel();
        await send('¿Dónde están las cifras de mi cartera?');
        expect(await screen.findByText('Carta de prueba')).toBeInTheDocument();
        expect(screen.queryByRole('button', { name: 'Reintentar' })).not.toBeInTheDocument();
        expect(chatWithPortfolio).toHaveBeenCalledTimes(1);
    });

    it('mientras responde muestra el indicador de escritura y bloquea el envío', async () => {
        let release: (v: { success: boolean; message: string }) => void = () => undefined;
        chatWithPortfolio.mockImplementation(() => new Promise((resolve) => { release = resolve; }));
        render(<GlobalBrain userId="u1" />);
        await openPanel();
        fireEvent.change(screen.getByLabelText('Pregunta al cerebro'), { target: { value: '¿Qué tesis tengo activas?' } });
        fireEvent.click(screen.getByRole('button', { name: 'Enviar pregunta' }));
        expect(await screen.findByText('GerarAI está escribiendo la respuesta.')).toBeInTheDocument();
        expect(screen.getByRole('button', { name: 'Enviar pregunta' })).toBeDisabled();
        await act(async () => { release({ success: true, message: 'Respuesta' }); });
        await waitFor(() => expect(screen.queryByText('GerarAI está escribiendo la respuesta.')).not.toBeInTheDocument());
    });

    it('tras enviar, el campo se vacía', async () => {
        chatWithPortfolio.mockResolvedValue({ success: true, message: 'Respuesta', citations: [] });
        render(<GlobalBrain userId="u1" />);
        await openPanel();
        await send('¿Cómo va mi cartera?');
        await screen.findByText('Respuesta');
        expect(screen.getByLabelText('Pregunta al cerebro')).toHaveValue('');
    });
});

describe('GlobalBrainPanel: errores del modo guía (ticker)', () => {
    async function openGuide() {
        render(<GlobalBrain userId="u1" />);
        act(() => {
            window.dispatchEvent(new CustomEvent('gerarai:open-brain', { detail: { ticker: 'ASTS' } }));
        });
        await screen.findByRole('dialog', { name: 'Cerebro GerarAI' }, { timeout: 10000 });
    }

    it('una excepción muestra el aviso de guía sin modificar nada', async () => {
        askResearchAssistantAction.mockRejectedValue(new Error('timeout'));
        await openGuide();
        await send('¿Merece la pena ASTS?');
        expect(await screen.findByText('No se pudo obtener la guía. Reintenta; no se ha modificado nada.')).toBeInTheDocument();
    });

    it('respuesta de guía sin texto: el resultado va a BrainGuideAnswer y el aviso queda en el contenido para el historial', async () => {
        askResearchAssistantAction.mockResolvedValue({ answer: '   ' });
        await openGuide();
        await send('¿Merece la pena ASTS?');
        // El panel pinta la respuesta estructurada (su copy de vacío es de
        // BrainGuideAnswer, probado en BrainGuideAnswer.test.tsx)…
        expect(await screen.findByTestId('guide-answer')).toBeInTheDocument();
        // …y el texto de reserva viaja en el contenido del mensaje: al
        // preguntar de nuevo, el historial lo lleva con el ticker.
        await send('¿Y sus riesgos?');
        const segunda = askResearchAssistantAction.mock.calls[1][0];
        expect(segunda.history).toContainEqual({ role: 'assistant', content: 'Guía de ASTS: respuesta sin texto.' });
    });

    it('pregunta de menos de 3 caracteres no llama al asistente y avisa de la longitud', async () => {
        await openGuide();
        await send('ab');
        expect(await screen.findByText('La pregunta debe tener entre 3 y 2000 caracteres.')).toBeInTheDocument();
        expect(askResearchAssistantAction).not.toHaveBeenCalled();
    });

    it('pregunta de más de 2000 caracteres no llama al asistente y avisa de la longitud', async () => {
        await openGuide();
        await send('a'.repeat(2001));
        expect(await screen.findByText('La pregunta debe tener entre 3 y 2000 caracteres.')).toBeInTheDocument();
        expect(askResearchAssistantAction).not.toHaveBeenCalled();
    });

    it('pregunta de 2000 caracteres justos sí llama al asistente', async () => {
        askResearchAssistantAction.mockResolvedValue({ answer: 'Respuesta guía' });
        await openGuide();
        await send('a'.repeat(2000));
        expect(await screen.findByTestId('guide-answer')).toBeInTheDocument();
        expect(askResearchAssistantAction).toHaveBeenCalled();
    });
});

describe('GlobalBrainPanel: errores del modo biblioteca', () => {
    async function openLibrary() {
        render(<><LibraryChat scope="library" label="Preguntar a la biblioteca" /><GlobalBrain userId="u1" /></>);
        act(() => { window.dispatchEvent(new Event('gerarai:open-brain')); });
        await screen.findByRole('dialog', { name: 'Cerebro GerarAI' }, { timeout: 10000 });
    }

    it('resultado no ok muestra el mensaje que devuelve la acción', async () => {
        askKnowledgeResult.mockResolvedValue({ ok: false, message: 'La biblioteca está indexando' });
        await openLibrary();
        await send('¿Qué dice Buffett de las deudas?');
        expect(await screen.findByText('La biblioteca está indexando')).toBeInTheDocument();
    });

    it('un 401 muestra sesión caducada', async () => {
        askKnowledgeResult.mockRejectedValue({ statusCode: 401, message: 'Unauthorized' });
        await openLibrary();
        await send('¿Qué dice Buffett de las deudas?');
        expect(await screen.findByText('Sesión caducada. Vuelve a iniciar sesión.')).toBeInTheDocument();
    });

    it('otro fallo muestra el error genérico de biblioteca', async () => {
        askKnowledgeResult.mockRejectedValue(new Error('500'));
        await openLibrary();
        await send('¿Qué dice Buffett de las deudas?');
        expect(await screen.findByText('No se pudo consultar la biblioteca. Inténtalo de nuevo.')).toBeInTheDocument();
    });

    it('un error cuyo mensaje menciona la sesión se muestra tal cual', async () => {
        askKnowledgeResult.mockRejectedValue(new Error('Tu sesión no llegó al servidor de la biblioteca'));
        await openLibrary();
        await send('¿Qué dice Buffett de las deudas?');
        expect(await screen.findByText('Tu sesión no llegó al servidor de la biblioteca')).toBeInTheDocument();
    });

    it('respuesta ok con mensaje pero sin fragmentos: el mensaje es el contenido del mensaje del asistente', async () => {
        askKnowledgeResult.mockResolvedValue({ ok: true, answer: { status: 'ok', retrieval: 'solo_texto', message: 'Solo hay cartas anuales, no trimestrales.', answers: [] } });
        await openLibrary();
        await send('¿Qué dice Buffett de las deudas?');
        expect(await screen.findByTestId('library-answer')).toBeInTheDocument();
        const writeText = vi.fn().mockResolvedValue(undefined);
        Object.assign(navigator, { clipboard: { writeText } });
        fireEvent.click(screen.getByRole('button', { name: 'Copiar' }));
        await waitFor(() => expect(writeText).toHaveBeenCalledWith('Solo hay cartas anuales, no trimestrales.'));
    });

    it('respuesta ok sin texto ni mensaje: el resultado va a BrainLibraryAnswer y el aviso de reserva queda en el contenido', async () => {
        askKnowledgeResult.mockResolvedValue({ ok: true, answer: { status: 'sin_datos', retrieval: 'solo_texto', message: null, answers: [] } });
        await openLibrary();
        await send('¿Qué dice Buffett de las deudas?');
        // El panel pinta la respuesta estructurada…
        expect(await screen.findByTestId('library-answer')).toBeInTheDocument();
        // …y el texto de reserva «La biblioteca no tiene datos sobre eso.» viaja en el
        // contenido del mensaje: es lo que copia el botón Copiar.
        const writeText = vi.fn().mockResolvedValue(undefined);
        Object.assign(navigator, { clipboard: { writeText } });
        fireEvent.click(screen.getByRole('button', { name: 'Copiar' }));
        await waitFor(() => expect(writeText).toHaveBeenCalledWith('La biblioteca no tiene datos sobre eso.'));
    });
});
