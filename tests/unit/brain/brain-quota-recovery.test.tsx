import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { GlobalBrain } from '@/components/brain/GlobalBrain';
import HeaderBrainButton from '@/components/brain/HeaderBrainButton';
import { LocaleProvider } from '@/lib/i18n/client';
import { askKnowledgeResult } from '@/lib/actions/knowledge-chat.actions';
import { askResearchAssistantAction } from '@/lib/research/assistant-actions';
import { AppError, ExternalAPIError } from '@/lib/types/errors';
import type { AiAvailability } from '@/lib/actions/ai-availability.actions';

// Panel, preflight, acción y selector de idioma reales; ninguna petición sale del proceso.
const { request } = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock('next/navigation', () => ({
    usePathname: () => '/research/POOL', useSearchParams: () => new URLSearchParams('section=tesis-actual'),
}));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: async () => ({ id: 'fixture' }) }));
vi.mock('@/lib/research/client', () => ({ researchRequest: request, jsonBody: JSON.stringify }));
vi.mock('@/lib/research/backend-error-locale', () => ({ requestLocale: async () => 'es' }));
vi.mock('@/lib/actions/knowledge-chat.actions', () => ({ askKnowledgeResult: vi.fn() }));
vi.mock('@/lib/research/assistant-actions', () => ({ askResearchAssistantAction: vi.fn() }));
vi.mock('@/components/search/TickerSearchInput', () => ({ TickerSearchInput: () => null }));

const ready: AiAvailability = {
    feature: 'chat', state: 'unverified', can_start: true, reason: 'not_probed', retry_after_seconds: null, resets_at: null,
};
const quota: AiAvailability = { ...ready, state: 'paused', can_start: false, reason: 'quota', retry_after_seconds: 3600 };
// Cuota de OpenCode Go agotada pero Gemini responde como respaldo.
const degradedGemini: AiAvailability = { ...ready, state: 'degraded', can_start: true, reason: 'quota', retry_after_seconds: 3600, provider: 'gemini' };
const question = '¿Qué riesgos tiene esta empresa?';
const chat = vi.fn();
let status: AiAvailability | null;
const read = vi.fn(async (url: string) => {
    if (url !== '/api/ai/availability?feature=chat' || !status) throw new Error('offline');
    return Response.json({ data: status, error: null });
});

beforeEach(() => {
    window.sessionStorage.clear();
    window.localStorage.clear();
    Element.prototype.scrollTo = vi.fn();
    status = ready;
    vi.stubGlobal('fetch', read.mockClear());
    chat.mockReset().mockResolvedValue({ answer: 'Respuesta local POOL', blocked: false, proposed_actions: [], sources: [] });
    request.mockReset().mockImplementation(async (path: string, init: RequestInit) => {
        if (path === '/api/chat') return chat(JSON.parse(String(init.body)));
        if (path === '/api/settings/llm/availability?feature=chat' && status) return status;
        throw new Error('offline');
    });
});
afterEach(() => vi.unstubAllGlobals());

async function open() {
    render(<><HeaderBrainButton /><GlobalBrain userId="fixture" /></>);
    fireEvent.click(screen.getByRole('button', { name: 'Abrir el cerebro' }));
    const input = await screen.findByLabelText('Pregunta al cerebro', undefined, { timeout: 10000 });
    await waitFor(() => expect(screen.queryByText(/Comprobando disponibilidad/)).not.toBeInTheDocument());
    expect(input).toHaveFocus();
    fireEvent.change(input, { target: { value: question } });
    return input;
}
const send = () => screen.getByRole('button', { name: /^Enviar pregunta/ });
const check = () => screen.getByRole('button', { name: 'Volver a comprobar' });
const enter = (input: HTMLElement) => fireEvent.keyDown(input, { key: 'Enter' });

describe('Cerebro en la ficha: cuota agotada y recuperación sin reenvíos', () => {
    it('si ya estaba en pausa, Enter no consume cuota; un fallo de lectura no levanta la pausa', async () => {
        status = quota;
        const input = await open();
        expect(send()).toBeDisabled();
        enter(input);
        status = null;
        fireEvent.click(check());
        expect(await screen.findByText(/Se mantiene el último bloqueo/)).toBeInTheDocument();
        enter(input);
        expect(chat).not.toHaveBeenCalled();
        expect(input).toHaveValue(question);
    });

    it('si el chat confirma un 429 tras el preflight, muestra una sola pausa y solo reenvía con otro Enter', async () => {
        chat.mockImplementationOnce(() => {
            status = { ...quota, resets_at: new Date(Date.now() + 15 * 60_000).toISOString() };
            throw new AppError('internal-only', 'RESEARCH_API_ERROR', 429);
        });
        const input = await open();
        enter(input);
        await waitFor(() => expect(chat).toHaveBeenCalledTimes(1));
        await waitFor(() => expect(input).toHaveValue(question));
        expect(screen.getAllByText(/cuota del proveedor de IA agotada|cuota de IA se agotó/i)).toHaveLength(1);
        expect(screen.getByTestId('ai-availability-state')).toHaveTextContent(/La cuota se renueva el/);
        expect(screen.queryByText(/internal-only/)).not.toBeInTheDocument();
        expect(send()).toBeDisabled();
        enter(input);
        expect(read).toHaveBeenCalledTimes(2);
        expect(request.mock.calls.map(([url]) => url)).toEqual([
            '/api/settings/llm/availability?feature=chat', '/api/chat', '/api/settings/llm/availability?feature=chat',
        ]);
        status = ready;
        fireEvent.click(check());
        await waitFor(() => expect(send()).toBeEnabled());
        expect(chat).toHaveBeenCalledTimes(1);
        enter(input);
        enter(input);
        expect(await screen.findByText('Respuesta local POOL')).toBeInTheDocument();
        expect(chat).toHaveBeenCalledTimes(2);
        expect(screen.getAllByText(question)).toHaveLength(1);
        expect(chat.mock.calls[1][0].page).toMatchObject({ ticker: 'POOL', view: { kind: 'company', tab: 'tesis' } });
        expect(chat.mock.calls[1][0].history).toEqual(chat.mock.calls[0][0].history);
        expect(input).toHaveValue('');
    });

    it('si no se pudo confirmar la cuota, conserva el borrador y no atribuye el 429 a Go', async () => {
        chat.mockImplementationOnce(() => {
            status = null;
            throw new AppError('internal-only', 'RESEARCH_API_ERROR', 429, { retryAfterSeconds: 180 });
        });
        const input = await open();
        enter(input);
        expect(await screen.findByText(/Hay demasiadas consultas ahora.*3 minutos/)).toBeInTheDocument();
        expect(screen.queryByText(/cuota del proveedor de IA agotada|cuota de IA se agotó/i)).toBeNull();
        expect(input).toHaveValue(question);
        expect(chat).toHaveBeenCalledTimes(1);
    });

    it('una caída de red no inventa cuota y no borra el borrador editado durante el envío', async () => {
        let reject!: (e: Error) => void;
        chat.mockImplementationOnce(() => new Promise((_, no) => { reject = no; }));
        const input = await open();
        enter(input);
        await waitFor(() => expect(chat).toHaveBeenCalledTimes(1));
        fireEvent.change(input, { target: { value: 'Borrador nuevo' } });
        await act(async () => reject(new ExternalAPIError('offline', 'research', new Error('offline'))));
        expect(await screen.findByText(/asistente no está disponible/)).toBeInTheDocument();
        expect(input).toHaveValue('Borrador nuevo');
        expect(screen.queryByText(/cuota del proveedor de IA agotada/i)).toBeNull();
        expect(chat).toHaveBeenCalledTimes(1);
    });

    it('un fallo de red sin bloqueo previo deja editar y recuperar el contexto de la empresa', async () => {
        status = null;
        const input = await open();
        expect(await screen.findByText(/No se ha podido comprobar la IA/)).toBeInTheDocument();
        expect(send()).toBeDisabled();
        enter(input);
        expect(input).toHaveValue(question);
        expect(chat).not.toHaveBeenCalled();
        status = ready;
        fireEvent.click(check());
        await waitFor(() => expect(send()).toBeEnabled());
        expect(chat).not.toHaveBeenCalled();
        enter(input);
        expect(await screen.findByText('Respuesta local POOL')).toBeInTheDocument();
        expect(chat).toHaveBeenCalledTimes(1);
        expect(chat.mock.calls[0][0].page).toMatchObject({ ticker: 'POOL', view: { kind: 'company', tab: 'tesis' } });
        expect(screen.getAllByText(question)).toHaveLength(1);
    });
});

describe('Biblioteca desde el Cerebro bloqueado', () => {
    const sources = () => screen.getByRole('button', { name: 'Buscar en Biblioteca sin IA' });
    const back = () => screen.getByRole('button', { name: 'Volver al chat' });
    const result = {
        entity_type: 'knowledge_chunk', entity_id: 23, metadata: { knowledge_document_id: 4 },
        title: 'Carta de ejemplo', text: 'Lectura original.', status: 'ready',
    };

    it('solo busca al confirmar, sin URL, historial ni modelo; volver restaura la pregunta y el foco', async () => {
        status = { ...quota, resets_at: '2999-12-13T00:00:00Z' };
        await open();
        expect(screen.queryByRole('button', { name: 'Volver a comprobar' })).toBeNull();
        expect(screen.getByRole('link', { name: /Biblioteca/ })).toHaveAttribute('target', '_blank');
        fireEvent.click(sources());
        const query = screen.getByRole('textbox', { name: 'Palabras clave' });
        expect(query).toHaveFocus();
        expect(query).toHaveValue(question);
        expect(request).not.toHaveBeenCalled();
        fireEvent.change(query, { target: { value: 'margen de seguridad' } });
        request.mockResolvedValueOnce({ items: [result, { ...result, entity_id: 24, text: 'Otro pasaje.' }] });
        fireEvent.click(screen.getByRole('button', { name: 'Buscar' }));
        expect(await screen.findByText('Lectura original.')).toBeInTheDocument();
        expect(screen.getAllByText('Carta de ejemplo')).toHaveLength(1);
        const link = screen.getByRole('link', { name: /Abrir documento/ });
        expect(link).toHaveAttribute('href', '/knowledge?document=4');
        expect(link).toHaveAttribute('target', '_blank');
        expect(link).toHaveAttribute('rel', 'noopener noreferrer');
        expect(request).toHaveBeenCalledTimes(1);
        const [path, init] = request.mock.calls[0];
        expect(path).toBe('/api/search');
        expect(init.method).toBe('POST');
        expect(JSON.parse(init.body)).toMatchObject({
            query: 'margen de seguridad', entity_types: ['knowledge_chunk'], statuses: ['ready'], include_vector: false,
        });
        expect(init.body).not.toContain(question);
        expect(window.location.search).toBe('');
        expect(JSON.stringify(window.sessionStorage)).not.toContain(question);
        expect(JSON.stringify(window.sessionStorage)).not.toContain('margen de seguridad');
        expect(askResearchAssistantAction).not.toHaveBeenCalled();
        expect(askKnowledgeResult).not.toHaveBeenCalled();
        fireEvent.click(back());
        const draft = screen.getByLabelText('Pregunta al cerebro');
        await waitFor(() => expect(draft).toHaveFocus());
        expect(draft).toHaveValue(question);
        expect(send()).toBeDisabled();
        expect(chat).not.toHaveBeenCalled();
    });

    it('la lectura fallida se reintenta sin consultar el chat y un cero real no parece una avería', async () => {
        status = null;
        await open();
        fireEvent.click(sources());
        request.mockRejectedValueOnce(new Error('offline')).mockResolvedValueOnce({ items: [] });
        fireEvent.click(screen.getByRole('button', { name: 'Buscar' }));
        expect(await screen.findByRole('alert')).toHaveTextContent('No se pudo buscar');
        expect(screen.getByRole('textbox')).toHaveValue(question);
        fireEvent.click(screen.getByRole('button', { name: 'Reintentar búsqueda' }));
        expect(await screen.findByText(/Sin coincidencias/)).toBeInTheDocument();
        expect(screen.queryByRole('alert')).toBeNull();
        expect(request.mock.calls.map(([url]) => url)).toEqual(['/api/search', '/api/search']);
        expect(read).toHaveBeenCalledTimes(1);
    });

    it('no muestra como fuente una respuesta fuera del filtro de documentos listos', async () => {
        status = quota;
        await open();
        fireEvent.click(sources());
        request.mockResolvedValueOnce({ items: [{ ...result, status: 'pending' }] });
        fireEvent.click(screen.getByRole('button', { name: 'Buscar' }));
        expect(await screen.findByRole('alert')).toHaveTextContent('No se pudo buscar');
        expect(screen.queryByText(result.text)).toBeNull();
        expect(screen.queryByText(/Sin coincidencias/)).toBeNull();
        expect(request).toHaveBeenCalledTimes(1);
    });

    it('una pregunta de chat de 2000 caracteres no se recorta ni se manda si supera el máximo de búsqueda', async () => {
        status = quota;
        const input = await open();
        const original = 'a'.repeat(2000);
        fireEvent.change(input, { target: { value: original } });
        expect(send()).toBeDisabled();
        fireEvent.click(sources());
        expect(screen.getByRole('textbox')).toHaveValue(original);
        expect(screen.getByRole('textbox')).toHaveAttribute('aria-invalid', 'true');
        expect(screen.getByRole('button', { name: 'Buscar' })).toBeDisabled();
        fireEvent.change(screen.getByRole('textbox'), { target: { value: 'a'.repeat(1000) } });
        expect(screen.getByRole('button', { name: 'Buscar' })).toBeEnabled();
        fireEvent.click(back());
        expect(screen.getByLabelText('Pregunta al cerebro')).toHaveValue(original);
        expect(request).not.toHaveBeenCalled();
    });

    it('la búsqueda no se repite al maximizar ni aparece en otra cuenta; una respuesta tardía se descarta', async () => {
        status = quota;
        const { rerender } = render(<LocaleProvider locale="en"><HeaderBrainButton /><GlobalBrain userId="fixture" /></LocaleProvider>);
        fireEvent.click(screen.getByRole('button', { name: /Open the brain/i }));
        fireEvent.click(await screen.findByRole('button', { name: 'Search Library without AI' }));
        fireEvent.change(screen.getByRole('textbox'), { target: { value: 'safety margin' } });
        let finish!: (data: unknown) => void;
        request.mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
        fireEvent.click(screen.getByRole('button', { name: 'Search' }));
        await waitFor(() => expect(request).toHaveBeenCalledTimes(1));
        fireEvent.click(screen.getByRole('button', { name: 'Maximize the brain' }));
        expect(screen.getByRole('button', { name: 'Searching…' })).toBeDisabled();
        rerender(<LocaleProvider locale="en"><HeaderBrainButton /><GlobalBrain userId="other" /></LocaleProvider>);
        fireEvent.click(screen.getByRole('button', { name: /Open the brain/i }));
        await act(async () => finish({ items: [result] }));
        expect(await screen.findByRole('textbox')).toHaveValue('');
        expect(screen.queryByText(result.text)).toBeNull();
        expect(request).toHaveBeenCalledTimes(1);
    });
});

describe('Cerebro: distinguir un aviso de una respuesta sin perder la pregunta', () => {
    it.each([
        { ...quota },
    ] as const)('cuota sin fecha en la acción ($state) después de una lectura apta en el panel', async block => {
        const input = await open();
        request.mockResolvedValueOnce(block);
        await act(async () => { enter(input); });
        expect(chat).not.toHaveBeenCalled();
        expect(send()).toBeDisabled();
        expect(input).toHaveValue(question);
        expect(screen.getByTestId('ai-availability-state')).toHaveTextContent(/Cuota del proveedor de IA agotada/);
        expect(screen.queryByText(/La cuota se renueva el/)).toBeNull();
        expect(JSON.stringify(window.sessionStorage)).not.toContain(question);
        fireEvent.click(check());
        await waitFor(() => expect(send()).toBeEnabled());
        expect(chat).not.toHaveBeenCalled();
        enter(input);
        expect(await screen.findByText('Respuesta local POOL')).toBeInTheDocument();
        expect(chat).toHaveBeenCalledTimes(1);
        expect(JSON.stringify(chat.mock.calls[0][0].history)).not.toContain(question);
        expect(screen.getAllByText(question)).toHaveLength(1);
    });

    it('degradado por cuota con Gemini activo: Enviar habilitado y aviso de respaldo', async () => {
        status = degradedGemini;
        const input = await open();
        expect(send()).toBeEnabled();
        expect(screen.getByTestId('ai-availability-state')).toHaveTextContent(/responderá Gemini como respaldo/);
        await act(async () => { enter(input); });
        expect(await screen.findByText('Respuesta local POOL')).toBeInTheDocument();
        expect(chat).toHaveBeenCalledTimes(1);
    });

    it.each([
        { path: 'chat_busy', fallback: true, fallback_reason: 'chat_busy' },
        { path: 'chat_hard_deadline', fallback: true, fallback_reason: 'chat_hard_deadline', deadline_seconds: 45 },
        { fallback: true, fallback_reason: 'chat_total_deadline', deadline_seconds: 45 },
        { path: 'hy4_blocked', fallback: false, fallback_reason: 'hy4_zero_cost_unverified' },
    ])('HTTP 200 sin respuesta ($fallback_reason): no persiste el aviso ni lo manda al reintentar', async trace => {
        const hy4 = trace.path === 'hy4_blocked';
        if (hy4) window.localStorage.setItem('gerarai.brain.chatModel', 'hy4-flash-free');
        const notice = 'Aviso de prueba, sin respuesta.';
        chat.mockResolvedValueOnce({
            answer: notice, blocked: false, proposed_actions: [], sources: [], confidence: 0,
            model: hy4 ? 'hy4-flash-free' : 'deterministic', llm_trace: trace,
        });
        const input = await open();
        enter(input);
        expect(await screen.findByText(notice)).toBeInTheDocument();
        expect(input).toHaveValue(question);
        expect(screen.queryByText(/El asistente no ha adjuntado fuentes/)).toBeNull();
        expect(JSON.stringify(window.sessionStorage)).not.toContain(notice);
        expect(JSON.stringify(window.sessionStorage)).not.toContain(question);
        expect(chat).toHaveBeenCalledTimes(1);
        fireEvent.click(screen.getByRole('button', { name: 'Reintentar' }));
        expect(await screen.findByText('Respuesta local POOL')).toBeInTheDocument();
        expect(chat).toHaveBeenCalledTimes(2);
        expect(chat.mock.calls[1][0]).toEqual(chat.mock.calls[0][0]);
        expect(screen.getAllByText(question)).toHaveLength(1);
        expect(JSON.stringify(window.sessionStorage)).toContain('Respuesta local POOL');
    });

    it('mantiene la respuesta determinista válida si solo agotó el plazo la recuperación de fuentes', async () => {
        status = { ...ready, state: 'degraded', reason: 'fallback' };
        chat.mockResolvedValueOnce({
            answer: 'Respuesta determinista útil.', blocked: false, proposed_actions: [], sources: [],
            model: 'deterministic', llm_trace: { fallback: true, fallback_reason: 'chat_total_deadline' },
        });
        const input = await open();
        enter(input);
        expect(await screen.findByText('Respuesta determinista útil.')).toBeInTheDocument();
        expect(input).toHaveValue('');
        expect(screen.queryByRole('button', { name: 'Reintentar' })).toBeNull();
        expect(JSON.stringify(window.sessionStorage)).toContain('Respuesta determinista útil.');
    });

    it('un 429 de Hy4 no hereda la pausa ni la espera de la cadena por defecto', async () => {
        window.localStorage.setItem('gerarai.brain.chatModel', 'hy4-flash-free');
        status = quota;
        chat.mockRejectedValueOnce(new AppError('internal-only', 'RESEARCH_API_ERROR', 429, { retryAfterSeconds: 180 }));
        const input = await open();
        await act(async () => { enter(input); });
        expect(request.mock.calls.map(([url]) => url)).toEqual(['/api/chat']);
        expect(chat.mock.calls[0][0].model).toBe('hy4-flash-free');
        expect(await screen.findByText(/Hay demasiadas consultas ahora.*3 minutos/)).toBeInTheDocument();
        expect(input).toHaveValue(question);
        expect(chat).toHaveBeenCalledTimes(1);
    });

    it.each(['AbortError', 'TimeoutError'])('%s no se guarda como respuesta ni reenvía solo', async name => {
        chat.mockRejectedValueOnce(new ExternalAPIError('internal-only', 'research', new DOMException('internal-only', name)));
        const input = await open();
        enter(input);
        const diagnostic = await screen.findByText(name === 'TimeoutError' ? /tarda más de lo normal/ : /asistente no está disponible/);
        expect(JSON.stringify(window.sessionStorage)).not.toContain(diagnostic.textContent);
        expect(screen.queryByText(/internal-only/)).toBeNull();
        expect(input).toHaveValue(question);
        expect(chat).toHaveBeenCalledTimes(1);
    });
});
