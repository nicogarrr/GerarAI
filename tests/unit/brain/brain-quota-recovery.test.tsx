import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { GlobalBrain } from '@/components/brain/GlobalBrain';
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
    render(<GlobalBrain userId="fixture" />);
    fireEvent(window, new CustomEvent('gerarai:open-brain'));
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
            status = { ...quota, resets_at: '2999-12-13T00:00:00Z' };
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
        expect(request).toHaveBeenCalledTimes(2);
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
        chat.mockRejectedValueOnce(new ExternalAPIError('offline', 'research', new Error('offline')));
        const input = await open();
        expect(await screen.findByText(/No se ha podido comprobar la IA/)).toBeInTheDocument();
        enter(input);
        expect(await screen.findByText(/asistente no está disponible/)).toBeInTheDocument();
        expect(input).toHaveValue(question);
        status = ready;
        fireEvent.click(check());
        await waitFor(() => expect(send()).toBeEnabled());
        expect(chat).toHaveBeenCalledTimes(1);
        enter(input);
        expect(await screen.findByText('Respuesta local POOL')).toBeInTheDocument();
        expect(chat.mock.calls[1][0].history).toEqual(chat.mock.calls[0][0].history);
        expect(screen.getAllByText(question)).toHaveLength(1);
    });
});
