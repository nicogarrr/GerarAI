const availability = vi.hoisted(() => ({ refresh: vi.fn(), canStart: true }));
// Preflight behavior is covered in ai/AiAvailabilityNotice.test.tsx.
vi.mock('@/components/ai/AiAvailabilityNotice', () => ({
    useAiAvailability: () => ({
        canStart: availability.canStart,
        refresh: availability.refresh,
        refreshStatus: async () => await availability.refresh()
            ? { kind: 'known', status: { feature: 'chat', state: 'unverified', can_start: true, reason: 'not_probed' } }
            : { kind: 'superseded' },
    }),
    AiAvailabilityNotice: () => null,
}));
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

let pathname = '/portfolio';
let search = '';
vi.mock('next/navigation', () => ({ useSearchParams: () => new URLSearchParams(search), usePathname: () => pathname }));

const askKnowledge = vi.fn();
vi.mock('@/lib/actions/knowledge-chat.actions', () => ({
    askKnowledge: (...a: unknown[]) => askKnowledge(...a),
    // El panel consume la variante tipada; el mock conserva el espia interno.
    askKnowledgeResult: async (...a: unknown[]) => ({ ok: true as const, answer: await askKnowledge(...a) }),
}));
vi.mock('@/components/brain/BrainLibraryAnswer', () => ({ BrainLibraryAnswer: () => <div>Citas conservadas</div> }));
const chatWithPortfolio = vi.fn();
vi.mock('@/lib/actions/brain.actions', () => ({ chatWithPortfolio: (...a: unknown[]) => chatWithPortfolio(...a) }));
const askResearchAssistantAction = vi.fn();
vi.mock('@/lib/research/assistant-actions', () => ({ askResearchAssistantAction: (...a: unknown[]) => askResearchAssistantAction(...a) }));
vi.mock('@/components/search/TickerSearchInput', () => ({
    TickerSearchInput: (p: { value: string; onValueChange: (v: string) => void; onSelect: (s: { symbol: string }) => void; onBlur: () => void; ariaLabel: string; placeholder: string }) => (
        <div>
            <input placeholder={p.placeholder} aria-label={p.ariaLabel} value={p.value} onChange={(e) => p.onValueChange(e.target.value)} onBlur={p.onBlur} />
            <button type="button" onClick={() => p.onSelect({ symbol: 'ASTS' })}>elegir ASTS</button>
        </div>
    ),
}));
vi.mock('@/components/brain/BrainGuideAnswer', () => ({
    BrainGuideAnswer: ({ result }: { result: { answer: string } }) => <div data-testid="guide-answer">{result.answer}</div>,
}));

import { StrictMode } from 'react';
import { GlobalBrainPanel } from '@/components/brain/GlobalBrainPanel';
import HeaderBrainButton from '@/components/brain/HeaderBrainButton';
import { LibraryChat } from '@/app/(root)/inversores/_components/LibraryChat';
import { renderToString } from 'react-dom/server';
import { EARLY_OPEN_CAPTURE_JS } from '@/lib/early-open';
import { GlobalBrain } from '@/components/brain/GlobalBrain';
import { BRAIN_OWNER_ATTR, OPEN_BRAIN_PENDING_KEY, openBrain, queueBrainOpen } from '@/lib/brain/open-brain';
import { BRAIN_CHAT_MODEL_KEY } from '@/lib/brain/chat-model';
import { brainStorageKey } from '@/lib/brain/conversation';

const KEY = brainStorageKey('u1');
const open = async () => {
    // Sin flotante: se abre como lo hace el botón de cabecera, por evento.
    fireEvent(window, new CustomEvent('gerarai:open-brain'));
    // El panel carga asíncrono (next/dynamic): aparece cuando llega el chunk.
    await screen.findByRole('dialog', { name: 'Cerebro GerarAI' }, { timeout: 10000 });
};
const box = () => screen.getByLabelText('Pregunta al cerebro');
const ask = (text: string) => {
    fireEvent.change(box(), { target: { value: text } });
    fireEvent.click(screen.getByRole('button', { name: /^Enviar pregunta/ }));
};

beforeEach(() => {
    // jsdom no implementa Element.scrollTo (el panel lo usa para ir al último mensaje).
    Element.prototype.scrollTo = vi.fn() as unknown as typeof Element.prototype.scrollTo;
    pathname = '/portfolio';
    window.history.replaceState(null, '', pathname);
    document.body.setAttribute(BRAIN_OWNER_ATTR, 'u1');
    search = '';
    availability.refresh.mockReset().mockResolvedValue(true);
    availability.canStart = true;
    chatWithPortfolio.mockReset();
    askKnowledge.mockReset();
    askResearchAssistantAction.mockReset();
    window.sessionStorage.clear();
    window.localStorage.clear();
});
afterEach(() => {
    document.body.removeAttribute(BRAIN_OWNER_ATTR);
    vi.useRealTimers();
});

describe('GlobalBrain: botón y apertura', () => {
    it('queues a HeaderBrainButton click before the brain listener mounts and consumes it once', async () => {
        pathname = '/knowledge';
        window.history.replaceState(null, '', pathname);
        // #7298: el acceso al Cerebro salio de BottomNav a la cabecera movil.
        const nav = render(<HeaderBrainButton />);
        expect(document.documentElement).not.toHaveAttribute('data-brain-ready');
        fireEvent.click(screen.getByRole('button', { name: 'Abrir el cerebro' }));
        expect(JSON.parse(window.sessionStorage.getItem(OPEN_BRAIN_PENDING_KEY)!)).toMatchObject({ owner: 'u1', detail: null });
        nav.unmount();
        const brain = render(<><div id="brain-library-context" data-scope="library" /><GlobalBrain userId="u1" /></>);
        expect(await screen.findByRole('dialog', { name: 'Cerebro GerarAI' }, { timeout: 10000 })).toBeVisible();
        expect(window.sessionStorage.getItem(OPEN_BRAIN_PENDING_KEY)).toBeNull();
        expect(screen.getByRole('button', { name: 'Volver al chat general' })).toBeVisible();
        brain.unmount();
        render(<GlobalBrain userId="u1" />);
        expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });

    it('a click on the library SSR button before hydration opens the brain with the library context', async () => {
        pathname = '/knowledge';
        window.history.replaceState(null, '', pathname);
        window.eval(EARLY_OPEN_CAPTURE_JS);
        const html = document.createElement('div');
        html.innerHTML = renderToString(<LibraryChat scope="library" authors={['Buffett']} label="Preguntar a la biblioteca" />);
        document.body.append(html);
        try {
            fireEvent.click(html.querySelector('button')!);
            expect(JSON.parse(sessionStorage.getItem(OPEN_BRAIN_PENDING_KEY)!)).toMatchObject({ owner: 'u1', detail: null });
            render(<GlobalBrain userId="u1" />);
            expect(await screen.findByRole('dialog', { name: 'Cerebro GerarAI' }, { timeout: 10000 })).toBeVisible();
            // Sin replay: el contexto biblioteca del marcador debe sobrevivir.
            expect(screen.getByRole('button', { name: 'Volver al chat general' })).toBeVisible();
            expect(sessionStorage.getItem(OPEN_BRAIN_PENDING_KEY)).toBeNull();
        } finally {
            html.remove();
        }
    });

    it('cerrado: no pinta ningún flotante sobre el contenido', () => {
        const { container } = render(<GlobalBrain userId="u1" />);
        expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
        expect(screen.queryByTestId('brain-fab')).not.toBeInTheDocument();
        expect(screen.queryByText('Pregunta al Cerebro')).not.toBeInTheDocument();
        expect(container.querySelector('.fixed')).toBeNull();
    });
    it('marca el documento como listo mientras está montado y lo desmarca al desmontar', () => {
        const { unmount } = render(<GlobalBrain userId="u1" />);
        expect(document.documentElement.hasAttribute('data-brain-ready')).toBe(true);
        unmount();
        expect(document.documentElement.hasAttribute('data-brain-ready')).toBe(false);
    });
    it('abrir muestra el diálogo modal con saludo y preguntas sugeridas que envían al pulsarlas', async () => {
        chatWithPortfolio.mockResolvedValueOnce({ success: true, message: 'Respuesta local' });
        render(<GlobalBrain userId="u1" />);
        await open();
        const dialog = screen.getByRole('dialog', { name: 'Cerebro GerarAI' });
        expect(dialog.tagName).toBe('DIALOG');
        expect((dialog as HTMLDialogElement).open).toBe(true);
        expect(dialog).not.toHaveAttribute('aria-modal');
        expect(await within(dialog).findByText(/Soy el cerebro de GerarAI/)).toBeInTheDocument();
        expect(document.body.style.overflow).toBe('');
        expect(document.activeElement).toBe(box());
        fireEvent.click(screen.getByRole('button', { name: '¿Qué riesgos tiene mi cartera?' }));
        // Auditoría 6, hallazgo 2: la sugerencia ENVÍA (antes solo rellenaba
        // el input y pulsarla parecía no hacer nada si el envío estaba
        // bloqueado). Tras el envío el borrador queda limpio.
        await waitFor(() => expect(chatWithPortfolio).toHaveBeenCalled());
        expect(chatWithPortfolio.mock.calls[0][0]).toBe('¿Qué riesgos tiene mi cartera?');
        expect(box()).toHaveValue('');
    });
    it('el cierre nativo desmonta el panel sin modificar el scroll del body', async () => {
        render(<GlobalBrain userId="u1" />);
        await open();
        // Native Escape defaults are browser-tested, not implemented in jsdom.
        act(() => { (screen.getByRole('dialog') as HTMLDialogElement).close(); });
        expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
        expect(document.body.style.overflow).toBe('');
    });
    it('el modal nativo no modifica los atributos aria-hidden/inert del fondo', async () => {
        const { container } = render(
            <div>
                <main id="page" aria-hidden="false">página</main>
                <GlobalBrain userId="u1" />
            </div>,
        );
        const page = container.querySelector('#page') as HTMLElement;
        await open();
        // Native inertness does not mutate these attributes. Browser tests
        // assert actual background focus rejection.
        expect(page.inert).toBeFalsy();
        expect(page).toHaveAttribute('aria-hidden', 'false');
        fireEvent.click(screen.getByRole('button', { name: 'Cerrar el cerebro' }));
        expect(page.inert).toBeFalsy();
        expect(page).toHaveAttribute('aria-hidden', 'false');
    });
    it('maximizar y restaurar alterna la etiqueta', async () => {
        render(<GlobalBrain userId="u1" />);
        await open();
        const panel = screen.getByRole('dialog');
        const original = panel.className;
        fireEvent.click(screen.getByRole('button', { name: 'Maximizar el cerebro' }));
        for (const edge of ['top', 'bottom', 'left', 'right']) {
            expect(panel.classList.contains(edge + '-[calc(1rem+env(safe-area-inset-' + edge + '))]')).toBe(true);
        }
        fireEvent.click(screen.getByRole('button', { name: 'Restaurar el cerebro' }));
        expect(panel.className).toBe(original);
        expect(screen.getByRole('button', { name: 'Maximizar el cerebro' })).toBeVisible();
    });
});

describe('GlobalBrain: native close wiring', () => {
    it('updates React state after native close without sending a message', async () => {
        render(<GlobalBrain userId="u1" />);
        await open();
        const panel = screen.getByRole('dialog') as HTMLDialogElement;
        expect(panel.open).toBe(true);
        act(() => { panel.close(); });
        expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
        expect(chatWithPortfolio).not.toHaveBeenCalled();
    });
});

describe('GlobalBrain: pastilla "Viendo"', () => {
    it('muestra la sección actual como enlace a la página', async () => {
        render(<GlobalBrain userId="u1" />);
        await open();
        const pill = screen.getByTestId('brain-page-context');
        expect(pill).toHaveTextContent('Página: Cartera');
        expect(pill).toHaveAttribute('href', '/portfolio');
    });
    it('en móvil se abrevian título y pastilla, pero el nombre accesible sigue completo', async () => {
        render(<GlobalBrain userId="u1" />);
        await open();
        // El diálogo se nombra con el título completo, no con la versión corta.
        expect(screen.getByRole('dialog', { name: 'Cerebro GerarAI' })).toBeInTheDocument();
        // La pastilla del enlace se anuncia como «Página: Cartera»: la etiqueta
        // corta de móvil va con aria-hidden y no se repite.
        expect(screen.getByRole('link', { name: 'Página: Cartera' })).toHaveAttribute('href', '/portfolio');
        expect(screen.getByTestId('brain-page-context')).toHaveAttribute('title', 'Página: Cartera');
    });
    it('un cambio de pestaña de AAPL actualiza el enlace y solo envía el descriptor permitido al chat', async () => {
        pathname = '/research/AAPL';
        search = 'view=valoracion&section=financieros&years=4&periodicity=quarterly&metrics=revenue';
        chatWithPortfolio.mockResolvedValue({ success: true, message: 'ok', citations: [], context: { label: 'AAPL', ticker: 'AAPL', company_name: 'Apple', company_resolved: true } });
        const { rerender } = render(<GlobalBrain userId="u1" />);
        await open();
        const pill = screen.getByTestId('brain-page-context');
        expect(pill).toHaveAttribute('href', '/research/AAPL?view=valoracion&section=financieros');
        expect(pill).toHaveTextContent('Página: AAPL · Finanzas');
        ask('¿Qué datos hay en esta pestaña?');
        await waitFor(() => expect(chatWithPortfolio).toHaveBeenCalledTimes(1));
        expect(chatWithPortfolio.mock.calls[0][2]).toEqual({ path: pathname, label: 'AAPL', ticker: 'AAPL', view: { kind: 'company', tab: 'finanzas' } });
        search = 'view=valoracion';
        rerender(<GlobalBrain userId="u1" />);
        expect(pill).toHaveAttribute('href', '/research/AAPL?view=valoracion');
        expect(pill).toHaveTextContent('Página: AAPL · Valoración');
        expect(pill).not.toHaveAttribute('title', 'Apple');
    });

    it.each([
        [true, 'Esta respuesta usa datos de la vista consultada: Cartera · Inteligencia.'],
        [false, 'No se pudieron consultar los datos de Cartera · Inteligencia para esta respuesta.'],
        [undefined, null],
    ])('no atribuye lectura de datos antes del resultado (%s)', async (view_used, expected) => {
        pathname = '/portfolio/intelligence';
        search = 'years=7&atribucion=todas';
        chatWithPortfolio.mockResolvedValue({ success: true, message: 'Respuesta fixture', citations: [], context: { label: 'Inteligencia', ticker: null, company_name: null, company_resolved: false, view_used } });
        render(<GlobalBrain userId="u1" />);
        await open();
        expect(screen.queryByTestId('brain-answer-view-status')).not.toBeInTheDocument();
        ask('¿Qué datos hay en esta pestaña?');
        await screen.findByText('Respuesta fixture');
        expect(chatWithPortfolio.mock.calls[0][2]).toEqual(expect.objectContaining({ view: { kind: 'portfolio', tab: 'inteligencia', years: 7 } }));
        if (expected) expect(screen.getByTestId('brain-answer-view-status')).toHaveTextContent(expected);
        else expect(screen.queryByTestId('brain-answer-view-status')).not.toBeInTheDocument();
    });

    it('en una página no identificable no hay pastilla', async () => {
        pathname = '/pagina-rara';
        render(<GlobalBrain userId="u1" />);
        await open();
        expect(screen.queryByTestId('brain-page-context')).not.toBeInTheDocument();
    });
    it('el eco del servidor manda sobre la etiqueta local y la pastilla navega a la ficha', async () => {
        chatWithPortfolio.mockResolvedValue({
            success: true, message: 'ok', citations: [],
            context: { label: 'ASTS', ticker: 'ASTS', company_name: 'AST SpaceMobile', company_resolved: true },
        });
        render(<GlobalBrain userId="u1" />);
        await open();
        ask('¿Cómo va ASTS?');
        await waitFor(() => expect(screen.getByTestId('brain-page-context')).toHaveTextContent('Página: ASTS'));
        expect(screen.getByTestId('brain-page-context')).toHaveAttribute('href', '/research/ASTS');
        expect(screen.getByTestId('brain-page-context')).toHaveAttribute('title', 'AST SpaceMobile');
    });
    it('un eco sin ticker deja la pastilla apuntando a la página local, y al navegar vuelve la etiqueta local', async () => {
        chatWithPortfolio.mockResolvedValue({
            success: true, message: 'ok', citations: [],
            context: { label: 'Mi cartera', ticker: null, company_name: null, company_resolved: false },
        });
        const { rerender } = render(<GlobalBrain userId="u1" />);
        await open();
        ask('¿Cómo va mi cartera?');
        await waitFor(() => expect(screen.getByTestId('brain-page-context')).toHaveTextContent('Página: Mi cartera'));
        expect(screen.getByTestId('brain-page-context')).toHaveAttribute('href', '/portfolio');
        pathname = '/watchlist';
        rerender(<GlobalBrain userId="u1" />);
        expect(screen.getByTestId('brain-page-context')).toHaveTextContent('Página: Seguimiento');
    });
});

describe('GlobalBrain: chat de cartera', () => {
    it('respuesta del equipo de expertos: dice quién respondió; una respuesta normal no', async () => {
        chatWithPortfolio.mockResolvedValueOnce({
            success: true, message: '**Fundamental**: sube [1]', citations: [], experts: ['fundamental', 'risk'],
        });
        render(<GlobalBrain userId="u1" />);
        await open();
        ask('¿Riesgo y fundamentales de ASTS?');
        expect(await screen.findByTestId('brain-expert-team')).toHaveTextContent('Respuesta del equipo de expertos: Fundamental · Riesgo');
        chatWithPortfolio.mockResolvedValueOnce({ success: true, message: 'Tienes 3 posiciones', citations: [] });
        ask('¿Cuántas posiciones tengo?');
        await screen.findByText('Tienes 3 posiciones');
        expect(screen.getAllByTestId('brain-expert-team')).toHaveLength(1);
    });
    it('envía pregunta recortada con userId, página e historial y pinta la respuesta markdown con fuentes', async () => {
        chatWithPortfolio.mockResolvedValue({
            success: true,
            message: 'Tienes **12** posiciones. Ver [ASTS](/research/ASTS) y [SEC](https://sec.gov/x).',
            citations: [{ document: 'Informe 10-K', url: 'https://sec.gov/10k', page: 3, locator: 'p3', kind: 'filing' }],
        });
        render(<GlobalBrain userId="u1" />);
        await open();
        await act(async () => { ask('  ¿Cuántas posiciones?  '); });
        expect(box()).toHaveValue('');
        const internal = await screen.findByRole('link', { name: 'ASTS' });
        expect(internal).toHaveAttribute('href', '/research/ASTS');
        expect(internal).not.toHaveAttribute('target');
        const external = screen.getByRole('link', { name: 'SEC' });
        expect(external).toHaveAttribute('target', '_blank');
        expect(external).toHaveAttribute('rel', expect.stringContaining('noopener'));
        expect(screen.getByRole('region', { name: 'Fuentes de la conversación' })).toHaveTextContent('Informe 10-K');
        expect(chatWithPortfolio).toHaveBeenCalledWith(
            '¿Cuántas posiciones?', 'u1',
            { path: '/portfolio', label: 'Cartera', ticker: null, view: { kind: 'portfolio', tab: 'resumen' } },
            [{ role: 'assistant', content: expect.stringContaining('Soy el cerebro') }],
        );
        expect(screen.getByRole('status').textContent).toBe(''); // región estable, vacía
    });
    it('dos respuestas con citas solapadas: una sola sección de fuentes por conversación, sin repetir', async () => {
        // Auditoría A10: «Fuentes de esta respuesta» se repetía por cada
        // respuesta del Cerebro. Ahora hay una sola sección al final del
        // historial, con cada fuente una sola vez.
        chatWithPortfolio
            .mockResolvedValueOnce({
                success: true, message: 'Primera respuesta',
                citations: [
                    { document: 'Informe 10-K', url: 'https://sec.gov/10k', page: 3, locator: 'p3', kind: 'filing' },
                    { document: 'Carta 2021', url: null, page: null, locator: 'c1', kind: 'doc' },
                ],
            })
            .mockResolvedValueOnce({
                success: true, message: 'Segunda respuesta',
                citations: [
                    { document: 'Informe 10-K', url: 'https://sec.gov/10k', page: 3, locator: 'p3', kind: 'filing' },
                    { document: 'Nota 2022', url: null, page: null, locator: 'n2', kind: 'doc' },
                ],
            });
        render(<GlobalBrain userId="u1" />);
        await open();
        ask('Primera pregunta');
        await screen.findByText('Primera respuesta');
        ask('Segunda pregunta');
        await screen.findByText('Segunda respuesta');
        expect(screen.getAllByRole('region', { name: 'Fuentes de la conversación' })).toHaveLength(1);
        const refs = screen.getAllByRole('navigation', { name: 'Fuentes de esta respuesta' });
        expect(refs).toHaveLength(2);
        const firstShared = within(refs[0]).getByRole('link', { name: /Informe 10-K/ });
        const secondShared = within(refs[1]).getByRole('link', { name: /Informe 10-K/ });
        expect(secondShared.getAttribute('href')).toBe(firstShared.getAttribute('href'));
        for (const link of within(refs[0]).getAllByRole('link')) expect(link).toHaveClass('min-h-11', 'min-w-11');
        expect(within(refs[0]).getByRole('list')).toHaveClass('flex-wrap');
        expect(within(refs[0]).getByRole('link', { name: /Carta 2021/ })).toBeInTheDocument();
        expect(within(refs[1]).queryByRole('link', { name: /Carta 2021/ })).not.toBeInTheDocument();
        expect(within(refs[1]).getByRole('link', { name: /Nota 2022/ })).toBeInTheDocument();
        fireEvent.click(secondShared);
        expect(document.getElementById(secondShared.getAttribute('href')!.slice(1))).toHaveFocus();
        expect(screen.getAllByText('Informe 10-K')).toHaveLength(1);
        expect(screen.getAllByText('Carta 2021')).toHaveLength(1);
        expect(screen.getAllByText('Nota 2022')).toHaveLength(1);
    });
    it('conserva el borrador editado mientras se comprueba disponibilidad', async () => {
        let resolve!: (allowed: boolean) => void;
        availability.refresh.mockReturnValue(new Promise<boolean>(r => { resolve = r; }));
        chatWithPortfolio.mockResolvedValue({ success: true, message: 'Respuesta primera', citations: [] });
        render(<GlobalBrain userId="u1" />);
        await open();
        ask('pregunta original');
        fireEvent.change(box(), { target: { value: 'borrador siguiente' } });
        await act(async () => { resolve(true); });
        expect(chatWithPortfolio).toHaveBeenCalledOnce();
        expect(chatWithPortfolio.mock.calls[0][0]).toBe('pregunta original');
        expect(box()).toHaveValue('borrador siguiente');
    });
    it('no borra ni envía el borrador cuando disponibilidad lo rechaza', async () => {
        availability.canStart = false;
        availability.refresh.mockResolvedValue(false);
        render(<GlobalBrain userId="u1" />);
        await open();
        await act(async () => {
            fireEvent.change(box(), { target: { value: 'pregunta sin disponibilidad' } });
            // El botón queda deshabilitado: el envío entra por el submit del
            // formulario y la disponibilidad lo rechaza dentro de send().
            fireEvent.submit(box().closest('form')!);
        });
        expect(chatWithPortfolio).not.toHaveBeenCalled();
        expect(box()).toHaveValue('pregunta sin disponibilidad');
        // El bloqueo no es silencioso: el aviso del pie es la única
        // fuente del motivo (aquí el mock del aviso no pinta nada) y el
        // botón queda deshabilitado con ese motivo. Antes el motivo se
        // añadía además como burbuja del asistente; en pausa ya no.
        expect(screen.getByRole('button', { name: /^Enviar pregunta/ })).toBeDisabled();
        expect(screen.queryByText(/No se ha podido comprobar la IA/)).toBeNull();
    });
    it('no envía si el texto es solo espacios (botón desactivado)', async () => {
        render(<GlobalBrain userId="u1" />);
        await open();
        fireEvent.change(box(), { target: { value: '   ' } });
        expect(screen.getByRole('button', { name: /^Enviar pregunta/ })).toBeDisabled();
        fireEvent.submit(box().closest('form')!);
        expect(chatWithPortfolio).not.toHaveBeenCalled();
    });
    it('fallo controlado del servidor: muestra su mensaje o uno genérico', async () => {
        chatWithPortfolio.mockResolvedValueOnce({ success: false, message: 'Límite diario alcanzado' });
        render(<GlobalBrain userId="u1" />);
        await open();
        ask('hola que tal');
        expect(await screen.findByText('Límite diario alcanzado')).toBeInTheDocument();
        chatWithPortfolio.mockResolvedValueOnce({ success: false, message: '' });
        ask('otra pregunta');
        expect(await screen.findByText('Lo siento, hubo un error desconocido.')).toBeInTheDocument();
    });
    it('excepción: avisa sin romper el panel y permite reintentar', async () => {
        chatWithPortfolio.mockRejectedValueOnce(new Error('boom'));
        render(<GlobalBrain userId="u1" />);
        await open();
        ask('hola que tal');
        expect(await screen.findByText(/No se pudo completar la respuesta/)).toBeInTheDocument();
        expect(box()).toHaveValue('hola que tal');
        expect(screen.getByRole('button', { name: /^Enviar pregunta/ })).toBeEnabled();
        expect(chatWithPortfolio).toHaveBeenCalledTimes(1);
        expect(screen.getByRole('status').textContent).toBe(''); // región estable, vacía
    });
    it('Copiar escribe el texto de la respuesta; no aparece en el saludo; si falla informa del error', async () => {
        chatWithPortfolio.mockResolvedValue({ success: true, message: 'Respuesta uno', citations: [] });
        const writeText = vi.fn().mockResolvedValue(undefined);
        Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
        render(<GlobalBrain userId="u1" />);
        await open();
        expect(screen.queryByRole('button', { name: 'Copiar' })).not.toBeInTheDocument();
        ask('pregunta uno');
        const copy = await screen.findByRole('button', { name: 'Copiar' });
        fireEvent.click(copy);
        await screen.findByRole('button', { name: 'Copiado' });
        expect(writeText).toHaveBeenCalledWith('Respuesta uno');
        writeText.mockRejectedValueOnce(new Error('denied'));
        fireEvent.click(screen.getByRole('button', { name: 'Copiado' }));
        await screen.findByRole('button', { name: 'No se pudo copiar' });
    });
});

describe('GlobalBrain: modo guía', () => {
    it('el botón Guía abre el selector; al perder el foco vacío se pliega; con ticker cambia el placeholder', async () => {
        render(<GlobalBrain userId="u1" />);
        await open();
        fireEvent.click(screen.getByRole('button', { name: 'Abrir la guía de investigación por empresa' }));
        const field = screen.getByLabelText('Ticker de la guía de investigación');
        expect(field).toHaveAttribute('placeholder', 'Ticker');
        expect(field).toHaveAttribute('aria-label', 'Ticker de la guía de investigación');
        expect(screen.getByRole('dialog')).toHaveClass('[&_[data-slot=popover-content]]:min-w-56');
        expect(field.parentElement?.parentElement).toHaveClass('w-[4.5rem]', 'shrink-0', 'sm:w-20');
        expect(document.getElementById('global-brain-title')).toHaveClass('shrink-0');
        expect(document.getElementById('global-brain-title')).not.toHaveClass('truncate');
        // En pantallas estrechas la pastilla puede encoger, no perder su nombre.
        expect(screen.getByTestId('brain-page-context')).toHaveClass('min-w-0', 'max-w-full');
        expect(screen.getByTestId('brain-page-context')).toHaveAccessibleName('Página: Cartera');
        fireEvent.blur(field);
        expect(screen.queryByLabelText('Ticker de la guía de investigación')).not.toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: 'Abrir la guía de investigación por empresa' }));
        fireEvent.change(screen.getByLabelText('Ticker de la guía de investigación'), { target: { value: 'asts' } });
        fireEvent.blur(screen.getByLabelText('Ticker de la guía de investigación'));
        expect(screen.getByLabelText('Ticker de la guía de investigación')).toBeInTheDocument();
        expect(box()).toHaveAttribute('placeholder', 'Pregunta sobre ASTS...');
    });
    it('con ticker pregunta al asistente de research (no al chat), en mayúsculas, con su página e historial', async () => {
        askResearchAssistantAction.mockResolvedValue({ mode: 'guide', status: 'answered', answer: 'Conclusión ASTS', sections: [] });
        render(<GlobalBrain userId="u1" />);
        await open();
        fireEvent.click(screen.getByRole('button', { name: 'Abrir la guía de investigación por empresa' }));
        fireEvent.click(screen.getByRole('button', { name: 'elegir ASTS' }));
        ask('¿Qué riesgos tiene?');
        expect(await screen.findByTestId('guide-answer')).toHaveTextContent('Conclusión ASTS');
        expect(chatWithPortfolio).not.toHaveBeenCalled();
        const arg = askResearchAssistantAction.mock.calls[0][0];
        expect(arg).toMatchObject({ mode: 'guide', question: '¿Qué riesgos tiene?', ticker: 'ASTS', page: { label: 'Cartera' } });
        expect(arg).not.toHaveProperty('review_id');
        // la respuesta de guía no tiene botón Copiar solo si... sí lo tiene (i > 0)
        expect(screen.getByRole('button', { name: 'Copiar' })).toBeInTheDocument();
    });
    it('respuesta de guía sin texto: se rotula con el ticker; el eco se aplica', async () => {
        askResearchAssistantAction.mockResolvedValue({
            mode: 'guide', status: 'insufficient_data', answer: '  ', sections: [],
            context: { label: 'ASTS', ticker: 'ASTS', company_name: null, company_resolved: true },
        });
        render(<GlobalBrain userId="u1" />);
        await open();
        fireEvent.click(screen.getByRole('button', { name: 'Abrir la guía de investigación por empresa' }));
        fireEvent.click(screen.getByRole('button', { name: 'elegir ASTS' }));
        ask('¿Y los números?');
        await screen.findByTestId('guide-answer');
        expect(screen.getByTestId('brain-page-context')).toHaveTextContent('Página: ASTS');
        expect(screen.getByRole('button', { name: 'Copiar' })).toBeInTheDocument();
    });
    it('pregunta demasiado corta o larga: se rechaza en cliente sin llamar al servidor', async () => {
        render(<GlobalBrain userId="u1" />);
        await open();
        fireEvent.click(screen.getByRole('button', { name: 'Abrir la guía de investigación por empresa' }));
        fireEvent.click(screen.getByRole('button', { name: 'elegir ASTS' }));
        ask('ab');
        expect(await screen.findByText('La pregunta debe tener entre 3 y 2000 caracteres.')).toBeInTheDocument();
        ask('x'.repeat(2001));
        await waitFor(() => expect(screen.getAllByText('La pregunta debe tener entre 3 y 2000 caracteres.')).toHaveLength(2));
        expect(askResearchAssistantAction).not.toHaveBeenCalled();
        expect(screen.getByRole('status').textContent).toBe(''); // región estable, vacía
    });
    it('fallo del asistente: avisa de que no se modificó nada', async () => {
        askResearchAssistantAction.mockRejectedValue(new Error('x'));
        render(<GlobalBrain userId="u1" />);
        await open();
        fireEvent.click(screen.getByRole('button', { name: 'Abrir la guía de investigación por empresa' }));
        fireEvent.click(screen.getByRole('button', { name: 'elegir ASTS' }));
        ask('¿Qué riesgos?');
        expect(await screen.findByText(/no se ha modificado nada/)).toBeInTheDocument();
    });
});

describe('GlobalBrain: apertura desde otras pantallas', () => {
    it('el evento abre el panel, ancla ticker y revisión, y precarga la pregunta; la revisión se puede quitar', async () => {
        askResearchAssistantAction.mockResolvedValue({ mode: 'guide', status: 'answered', answer: 'ok', sections: [] });
        render(<GlobalBrain userId="u1" />);
        act(() => openBrain({ ticker: 'asts', review_id: 7, question: '¿Cambió la tesis?' }));
        await screen.findByRole('dialog', undefined, { timeout: 10000 });
        expect(box()).toHaveValue('¿Cambió la tesis?');
        expect(screen.getByText(/Revisión #7/)).toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: /^Enviar pregunta/ }));
        await screen.findByTestId('guide-answer');
        expect(askResearchAssistantAction.mock.calls[0][0]).toMatchObject({ ticker: 'ASTS', review_id: 7 });
        fireEvent.click(screen.getByRole('button', { name: 'Quitar la revisión anclada' }));
        expect(screen.queryByText(/Revisión #7/)).not.toBeInTheDocument();
    });
    it('una apertura sin ticker no hereda el ancla anterior', async () => {
        render(<GlobalBrain userId="u1" />);
        act(() => openBrain({ ticker: 'ASTS', review_id: 3 }));
        expect(await screen.findByText(/Revisión #3/)).toBeInTheDocument();
        act(() => openBrain({ question: 'x'.repeat(2500) }));
        await waitFor(() => expect(screen.queryByText(/Revisión #3/)).not.toBeInTheDocument());
        expect((box() as HTMLInputElement).value).toHaveLength(2000);
        expect(box()).toHaveAttribute('placeholder', 'Pregunta al cerebro...');
    });
    it('el handoff pendiente en sessionStorage se recoge al montar, una sola vez', async () => {
        queueBrainOpen({ ticker: 'KO', question: 'hola KO' });
        render(<GlobalBrain userId="u1" />);
        // El handoff se aplica en un microtask (no setState síncrono en el efecto).
        expect(await screen.findByRole('dialog', undefined, { timeout: 10000 })).toBeInTheDocument();
        expect(box()).toHaveValue('hola KO');
        expect(window.sessionStorage.getItem(OPEN_BRAIN_PENDING_KEY)).toBeNull();
        expect(box()).toHaveAttribute('placeholder', 'Pregunta sobre KO...');
    });
    it('retiene la guía mientras está en la ruta de origen y la consume en destino sin enviar el borrador', async () => {
        pathname = '/research/assistant';
        window.history.replaceState(null, '', pathname);
        queueBrainOpen({ ticker: 'MSFT', review_id: 7, question: 'Pendiente para MSFT' }, '/research/MSFT');
        const shell = render(<GlobalBrain userId="u1" />);
        await act(async () => {});
        expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
        expect(sessionStorage.getItem(OPEN_BRAIN_PENDING_KEY)).not.toBeNull();
        pathname = '/research/MSFT';
        shell.rerender(<GlobalBrain userId="u1" />);
        await screen.findByRole('dialog', undefined, { timeout: 10000 });
        expect(box()).toHaveValue('Pendiente para MSFT');
        expect(screen.getByText(/Revisión #7/)).toBeInTheDocument();
        expect(askResearchAssistantAction).not.toHaveBeenCalled();
        expect(chatWithPortfolio).not.toHaveBeenCalled();
        expect(sessionStorage.getItem(OPEN_BRAIN_PENDING_KEY)).toBeNull();
        const panel = screen.getByRole('dialog') as HTMLDialogElement;
        act(() => panel.close());
        await open();
        expect(box()).toHaveValue('');
        expect(screen.queryByText(/Revisión #7/)).not.toBeInTheDocument();
    });

    it('descarta un handoff de otra cuenta aunque la ruta sea la misma', async () => {
        queueBrainOpen({ ticker: 'KO', question: 'Secreto de u1' });
        render(<GlobalBrain userId="u2" />);
        await act(async () => {});
        expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
        expect(sessionStorage.getItem(OPEN_BRAIN_PENDING_KEY)).toBeNull();
    });

    it('un handoff corrupto se ignora sin abrir el panel', () => {
        window.sessionStorage.setItem(OPEN_BRAIN_PENDING_KEY, '{no json');
        render(<GlobalBrain userId="u1" />);
        expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });
});

describe('GlobalBrain: persistencia', () => {
    it('restaura la conversación guardada del usuario y la guarda (sin el payload de guía) tras cada cambio', async () => {
        window.sessionStorage.setItem(KEY, JSON.stringify([
            { role: 'assistant', content: 'Saludo guardado' },
            { role: 'user', content: 'Pregunta previa' },
        ]));
        chatWithPortfolio.mockResolvedValue({ success: true, message: 'Nueva respuesta', citations: [{ document: 'D', url: null, page: null, locator: 'l', kind: 'filing' }] });
        render(<GlobalBrain userId="u1" />);
        await open();
        // La restauración se aplica en un microtask tras montar.
        expect(await screen.findByText('Saludo guardado')).toBeInTheDocument();
        expect(screen.getByText('Pregunta previa')).toBeInTheDocument();
        expect(screen.queryByRole('group', { name: 'Preguntas sugeridas' })).not.toBeInTheDocument();
        ask('¿Y ahora?');
        await screen.findByText('Nueva respuesta');
        await waitFor(() => {
            const saved = JSON.parse(window.sessionStorage.getItem(KEY)!);
            expect(saved.map((m: { content: string }) => m.content)).toEqual(['Saludo guardado', 'Pregunta previa', '¿Y ahora?', 'Nueva respuesta']);
            expect(saved[3].citations).toHaveLength(1);
        });
    });
    it('la conversación de otro usuario no se carga', async () => {
        window.sessionStorage.setItem(brainStorageKey('otro'), JSON.stringify([{ role: 'assistant', content: 'Secreto de otro' }]));
        render(<GlobalBrain userId="u1" />);
        await open();
        expect(screen.queryByText('Secreto de otro')).not.toBeInTheDocument();
        expect(await screen.findByText(/Soy el cerebro de GerarAI/)).toBeInTheDocument();
    });
    it('sessionStorage bloqueado: el panel sigue funcionando', async () => {
        vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => { throw new Error('blocked'); });
        vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new Error('quota'); });
        chatWithPortfolio.mockResolvedValue({ success: true, message: 'Sigue', citations: [] });
        render(<GlobalBrain userId="u1" />);
        await open();
        ask('pregunta sin storage');
        expect(await screen.findByText('Sigue')).toBeInTheDocument();
    });
});


describe('Cerebro único: biblioteca y cartas', () => {
  it('handoff elimina ticker anterior y conserva autor, modo y endpoint de conocimiento', async () => {
    pathname = '/inversores';
    askKnowledge.mockResolvedValue({ answers: [], message: 'Sin datos guardados', status: 'sin_datos', retrieval: 'solo_texto' });
    render(<GlobalBrain userId="u1" />);
    act(() => openBrain({ ticker: 'UBER' }));
    await screen.findByRole('dialog', undefined, { timeout: 10000 });
    act(() => openBrain({ knowledge: { scope: 'letters', authors: ['Buffett'] }, question: '¿Recompras?' }));
    expect(screen.queryByLabelText('Ticker de la guía de investigación')).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Autor'), { target: { value: 'Buffett' } });
    fireEvent.click(screen.getByRole('checkbox'));
    fireEvent.click(screen.getByRole('button', { name: /^Enviar pregunta/ }));
    // La firma actual de askKnowledge tiene 7 parametros (documentId y ticker sin
    // valor -> undefined): hay que esperar los 7 o la aridad no casa y waitFor agota.
    await waitFor(() => expect(askKnowledge).toHaveBeenCalledWith('¿Recompras?', 'letters', 'Buffett', 'analisis', expect.objectContaining({ path: '/inversores' }), undefined, undefined));
    expect(chatWithPortfolio).not.toHaveBeenCalled();
    expect(askResearchAssistantAction).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Volver al chat general' }));
    expect(screen.queryByRole('checkbox')).not.toBeInTheDocument();
  });

  it('en pausa por cuota, la Biblioteca sigue enviando: recibe fragmentos sin síntesis (A13-H2)', async () => {
    pathname = '/knowledge';
    availability.canStart = false;
    availability.refresh.mockResolvedValue(false);
    askKnowledge.mockResolvedValue({ answers: [], message: 'Fragmentos encontrados. Síntesis no disponible.', status: 'fragmentos', retrieval: 'solo_texto' });
    render(<GlobalBrain userId="u1" />);
    act(() => openBrain({ knowledge: { scope: 'library' }, question: '¿Qué es el margen de seguridad?' }));
    await screen.findByRole('dialog', undefined, { timeout: 10000 });
    // Enviar NO queda deshabilitado por la pausa en modo conocimiento.
    expect(screen.getByRole('button', { name: /^Enviar pregunta/ })).not.toBeDisabled();
    fireEvent.click(screen.getByRole('button', { name: /^Enviar pregunta/ }));
    await waitFor(() => expect(askKnowledge).toHaveBeenCalledWith('¿Qué es el margen de seguridad?', 'library', '', 'respuesta', expect.objectContaining({ path: '/knowledge' }), undefined, undefined));
    expect(chatWithPortfolio).not.toHaveBeenCalled();
    // La burbuja con `library` pinta BrainLibraryAnswer (aquí mockeada a
    // «Citas conservadas»): el texto del mensaje no se renderiza como tal,
    // la respuesta llega como resultado de biblioteca con sus citas.
    expect(await screen.findByText('Citas conservadas')).toBeInTheDocument();
  });
});

it('401 de biblioteca se muestra como sesión caducada sin borrar conversación', async () => {
  pathname = '/knowledge';
  askKnowledge.mockRejectedValue(Object.assign(new Error('Unauthorized'), {statusCode:401}));
  render(<GlobalBrain userId="u1" />);
  act(() => openBrain({knowledge:{scope:'library'},question:'Pregunta válida'}));
  await screen.findByRole('dialog', undefined, { timeout: 10000 });
  fireEvent.click(screen.getByRole('button',{name:'Enviar pregunta'}));
  await screen.findByText('Sesión caducada. Vuelve a iniciar sesión.');
  expect(screen.getByText('Pregunta válida')).toBeInTheDocument();
});

describe('GlobalBrain: autoscroll y prefers-reduced-motion', () => {
    // jsdom no implementa matchMedia: cada caso lo define antes de abrir el
    // panel (el efecto de autoscroll lo consulta al llegar un mensaje).
    const setMatchMedia = (reduce: boolean) => {
        window.matchMedia = ((query: string) => ({
            matches: reduce,
            media: query,
            onchange: null,
            addListener() {},
            removeListener() {},
            addEventListener() {},
            removeEventListener() {},
            dispatchEvent: () => false,
        })) as unknown as typeof window.matchMedia;
    };
    afterEach(() => {
        delete (window as Partial<Window>).matchMedia;
    });

    it.each([
        [true, 'auto'],
        [false, 'smooth'],
    ] as const)('reduce=%s → behavior "%s" en el autoscroll', async (reduce, behavior) => {
        setMatchMedia(reduce);
        render(<GlobalBrain userId="u1" />);
        await open();
        await waitFor(() => expect(Element.prototype.scrollTo).toHaveBeenCalled());
        expect(Element.prototype.scrollTo).toHaveBeenCalledWith(expect.objectContaining({ behavior }));
    });

    it('sin matchMedia (jsdom) el fallback es "smooth"', async () => {
        render(<GlobalBrain userId="u1" />);
        await open();
        await waitFor(() => expect(Element.prototype.scrollTo).toHaveBeenCalled());
        expect(Element.prototype.scrollTo).toHaveBeenCalledWith(expect.objectContaining({ behavior: 'smooth' }));
    });
});

describe('GlobalBrain: library response variants remain intact', () => {
    beforeEach(() => { pathname = '/knowledge'; });
    it.each([
        { text: 'Texto con referencia', author: 'Buffett', page_number: 12, publication_date: '2026-01-01' },
        { text: null, author: null, page_number: null, publication_date: null },
    ])('renders a cited library answer without changing the endpoint ($author)', async (variant) => {
        askKnowledge.mockResolvedValue({ answers: [{ text: variant.text, citation: { ...variant, quote: 'Cita fixture', title: 'Carta fixture', chunk_index: 0 } }], status: 'ok', retrieval: 'solo_texto' });
        render(<GlobalBrain userId="u1" />);
        act(() => openBrain({ knowledge: { scope: 'library' }, question: 'Pregunta de biblioteca' }));
        await screen.findByRole('dialog', undefined, { timeout: 10000 });
        fireEvent.click(screen.getByRole('button', { name: /^Enviar pregunta/ }));
        await screen.findByText('Citas conservadas');
        expect(askKnowledge).toHaveBeenCalled();
    });
    it.each([new Error('backend unavailable'), new Error('401 sesión terminada'), null])('keeps library failure handling (%s)', async (error) => {
        askKnowledge.mockRejectedValue(error);
        render(<GlobalBrain userId="u1" />);
        act(() => openBrain({ knowledge: { scope: 'library' }, question: 'Pregunta válida' }));
        await screen.findByRole('dialog', undefined, { timeout: 10000 });
        fireEvent.click(screen.getByRole('button', { name: /^Enviar pregunta/ }));
        await waitFor(() => expect(screen.getByRole('status').textContent).toBe('')); // región estable, vacía
        expect(askKnowledge).toHaveBeenCalled();
    });
});


describe('GlobalBrainPanel native lifecycle', () => {
    it('ignores a queued stale close after reopen, uses current callback and cleans up', () => {
        const oldClose = vi.fn();
        const currentClose = vi.fn();
        const props = { userId: 'u1', knowledge: null, openDetail: null, messages: [], setMessages: vi.fn(), onClearKnowledge: vi.fn() };
        const view = render(<StrictMode><GlobalBrainPanel {...props} onClose={oldClose} /></StrictMode>);
        const dialog = screen.getByRole('dialog') as HTMLDialogElement;
        expect(dialog.open).toBe(true);
        // Browser StrictMode cleanup may queue a close event, then reopen.
        fireEvent(dialog, new Event('close'));
        expect(oldClose).not.toHaveBeenCalled();
        view.rerender(<StrictMode><GlobalBrainPanel {...props} onClose={currentClose} /></StrictMode>);
        act(() => dialog.close());
        expect(currentClose).toHaveBeenCalledOnce();
        expect(oldClose).not.toHaveBeenCalled();
        // Cleanup closes a reopened modal but must not call either callback.
        act(() => dialog.showModal());
        view.unmount();
        expect(dialog.open).toBe(false);
        expect(currentClose).toHaveBeenCalledOnce();
    });
});

it('does not carry a previous library handoff into a company page', async () => {
    pathname = '/research/ASTS';
    chatWithPortfolio.mockResolvedValue({ success: true, message: 'Respuesta', citations: [] });
    render(<><div id="brain-library-context" data-scope="library" /><GlobalBrain userId="u1" /></>);
    act(() => openBrain({ knowledge: { scope: 'letters' }, question: '¿Qué ha cambiado?' }));
    await screen.findByRole('dialog', { name: 'Cerebro GerarAI' });
    expect(screen.queryByRole('button', { name: 'Volver al chat general' })).not.toBeInTheDocument();
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: /^Enviar pregunta/ })); });
    expect(askKnowledge).not.toHaveBeenCalled();
    expect(chatWithPortfolio.mock.calls[0][2]).toMatchObject({ path: '/research/ASTS', ticker: 'ASTS' });
});

it('does not send a retired local model or silently switch provider on open', async () => {
    chatWithPortfolio.mockResolvedValue({ success: true, message: 'Respuesta', citations: [] });
    window.localStorage.setItem(BRAIN_CHAT_MODEL_KEY, 'hy4-flash-free');
    const view = render(<GlobalBrain userId="u1" />);
    await open();
    await act(async () => { ask('Consulta con HY'); });
    expect(chatWithPortfolio).not.toHaveBeenCalled();
    expect(box()).toHaveValue('Consulta con HY');
    expect(window.localStorage.getItem(BRAIN_CHAT_MODEL_KEY)).toBe('hy4-flash-free');
    const settings = screen.getByRole('link', { name: /Revisar el modelo/ });
    expect(settings).toHaveAttribute('href', '/settings/ia#chat-model');
    expect(settings).toHaveAttribute('target', '_blank');
    view.unmount();
    window.localStorage.removeItem(BRAIN_CHAT_MODEL_KEY);
    render(<GlobalBrain userId="u1" />);
    await open();
    await act(async () => { ask('Consulta con defecto'); });
    expect(chatWithPortfolio.mock.calls[0]).toHaveLength(4);
});

it('does not auto-send a blocked handoff after changing model in Settings', async () => {
    window.localStorage.setItem(BRAIN_CHAT_MODEL_KEY, 'hy4-flash-free');
    render(<GlobalBrain userId="u1" />);
    act(() => openBrain({ question: '¿Qué ha cambiado?', send: true }));
    await screen.findByRole('dialog', { name: 'Cerebro GerarAI' });
    expect(box()).toHaveValue('¿Qué ha cambiado?');
    expect(chatWithPortfolio).not.toHaveBeenCalled();
    window.localStorage.removeItem(BRAIN_CHAT_MODEL_KEY);
    await act(async () => { window.dispatchEvent(new Event('storage')); });
    expect(chatWithPortfolio).not.toHaveBeenCalled();
    expect(box()).toHaveValue('¿Qué ha cambiado?');
    expect(screen.getByRole('button', { name: /^Enviar pregunta/ })).toBeEnabled();
});

it('still routes doctrine and ticker questions independently of a retired chat model', async () => {
    window.localStorage.setItem(BRAIN_CHAT_MODEL_KEY, 'hy4-flash-free');
    askKnowledge.mockResolvedValue({ answers: [], message: 'Sin datos guardados', status: 'sin_datos', retrieval: 'solo_texto' });
    askResearchAssistantAction.mockResolvedValue({ mode: 'guide', status: 'answered', answer: 'Conclusión ASTS', sections: [] });
    render(<GlobalBrain userId="u1" />);
    await open();
    await act(async () => { ask('¿Qué dice la biblioteca sobre el margen de seguridad?'); });
    expect(askKnowledge).toHaveBeenCalledOnce();
    act(() => openBrain({ ticker: 'ASTS' }));
    await act(async () => { ask('¿Qué riesgos tiene?'); });
    expect(askResearchAssistantAction).toHaveBeenCalledOnce();
    expect(chatWithPortfolio).not.toHaveBeenCalled();
});

it('does not offer a model combobox inside the panel (it lives in Settings)', async () => {
 render(<GlobalBrain userId="u1"/>);await open();
 expect(screen.queryByRole('combobox',{name:'Modelo del chat general'})).not.toBeInTheDocument();
 act(()=>openBrain({ticker:'ASTS'}));
 expect(screen.queryByRole('combobox',{name:'Modelo del chat general'})).not.toBeInTheDocument();
 act(()=>openBrain({knowledge:{scope:'library'}}));
 expect(screen.queryByRole('combobox',{name:'Modelo del chat general'})).not.toBeInTheDocument();
});
