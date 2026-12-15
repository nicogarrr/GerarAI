vi.mock('@/components/ai/AiAvailabilityNotice', () => ({
    useAiAvailability: () => ({ canStart: true, refresh: async () => true }),
    AiAvailabilityNotice: () => null,
}));
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

let pathname: string | null = '/portfolio';
vi.mock('next/navigation', () => ({ useSearchParams: () => new URLSearchParams(), usePathname: () => pathname }));
const askKnowledge = vi.fn();
vi.mock('@/lib/actions/knowledge-chat.actions', () => ({
    askKnowledge: (...a: unknown[]) => askKnowledge(...a),
    askKnowledgeResult: async (...a: unknown[]) => ({ ok: true as const, answer: await askKnowledge(...a) }),
}));
const chatWithPortfolio = vi.fn();
vi.mock('@/lib/actions/brain.actions', () => ({ chatWithPortfolio: (...a: unknown[]) => chatWithPortfolio(...a) }));
vi.mock('@/lib/research/assistant-actions', () => ({ askResearchAssistantAction: vi.fn() }));

import { GlobalBrain } from '@/components/brain/GlobalBrain';
import { openBrain, type KnowledgeBrainContext } from '@/lib/brain/open-brain';
import { LibraryChat } from '@/app/(root)/inversores/_components/LibraryChat';
import { LocaleProvider } from '@/lib/i18n/client';
import type { Locale } from '@/lib/i18n/locale';
import { brainStorageKey } from '@/lib/brain/conversation';

const open = async () => {
    fireEvent(window, new CustomEvent('gerarai:open-brain'));
    await screen.findByRole('dialog', { name: 'Cerebro GerarAI' }, { timeout: 10000 });
};

// Doctrine pages supply both the route context and the page's LibraryChat marker.
async function openDoctrine(path: string, knowledge: KnowledgeBrainContext, question?: string, locale: Locale = 'es') {
    pathname = path;
    render(<LocaleProvider locale={locale}><LibraryChat {...knowledge} label="Abrir biblioteca (fixture)" /><GlobalBrain userId="u1" /></LocaleProvider>);
    await act(async () => {});
    if (question) act(() => openBrain({ knowledge, question }));
    else fireEvent.click(screen.getByRole('button', { name: 'Abrir biblioteca (fixture)' }));
    return screen.findByRole('dialog', { name: locale === 'es' ? 'Cerebro GerarAI' : 'GerarAI Brain' }, { timeout: 10000 });
}

const writeText = vi.fn();
beforeEach(() => {
    pathname = '/portfolio';
    writeText.mockReset();
    Object.assign(navigator, { clipboard: { writeText } });
    Element.prototype.scrollTo = vi.fn() as unknown as typeof Element.prototype.scrollTo;
    window.sessionStorage.clear();
    askKnowledge.mockReset();
    chatWithPortfolio.mockReset();
});

describe('GlobalBrainPanel: pastilla de contexto y anclas', () => {
    it('handoff con review_id ancla la pregunta: chip visible y quitable', async () => {
        render(<GlobalBrain userId="u1" />);
        act(() => openBrain({ review_id: 123, ticker: 'ASTS', question: '¿Qué dice la revisión?' }));
        await screen.findByRole('dialog', undefined, { timeout: 10000 });
        await screen.findByText('Revisión #123');
        fireEvent.click(screen.getByRole('button', { name: 'Quitar la revisión anclada' }));
        expect(screen.queryByText('Revisión #123')).toBeNull();
    });

    it('modo cartas con título de documento: la cabecera nombra la carta, no "Cartas" genérico', async () => {
        await openDoctrine('/inversores/cartas/7', { scope: 'letters', documentTitle: 'Carta 1984', documentId: 7 });
        expect(screen.getByText(/Carta: Carta 1984/)).toBeTruthy();
    });

    it('modo biblioteca sin título: la cabecera dice Biblioteca', async () => {
        await openDoctrine('/knowledge', { scope: 'library' });
        expect(screen.getByText(/Biblioteca · Doctrina/)).toBeVisible();
    });

    it('keeps the scrollable Library controls keyboard-reachable and separate from the composer', async () => {
        const dialog = await openDoctrine('/knowledge', { scope: 'library', authors: ['Fixture'] });
        const controls = within(dialog).getByRole('region', { name: 'Biblioteca' });
        expect(controls).toHaveAttribute('tabindex', '0');
        expect(controls).toHaveClass('overflow-y-auto');
        expect(within(controls).getByText('Autor y análisis')).toBeVisible();
        expect(within(controls).queryByLabelText('Pregunta al cerebro')).not.toBeInTheDocument();
        expect(within(dialog).getByLabelText('Pregunta al cerebro')).toBeVisible();
    });

    it('una ficha no hereda el modo Biblioteca de un marcador anterior a la navegación', async () => {
        pathname = '/knowledge';
        const page = <><LibraryChat scope="library" label="Abrir biblioteca (fixture)" /><GlobalBrain userId="u1" /></>;
        const view = render(page);
        await open();
        expect(screen.getByText(/Biblioteca · Doctrina/)).toBeVisible();
        fireEvent.click(screen.getByRole('button', { name: 'Cerrar el cerebro' }));
        await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());

        pathname = '/research/SYN';
        view.rerender(<><LibraryChat scope="library" label="Abrir biblioteca (fixture)" /><GlobalBrain userId="u1" /></>);
        await open();
        expect(screen.queryByText(/Biblioteca · Doctrina/)).not.toBeInTheDocument();
        expect(screen.getByLabelText('Pregunta al cerebro').tagName).toBe('INPUT');
        expect(askKnowledge).not.toHaveBeenCalled();
        expect(chatWithPortfolio).not.toHaveBeenCalled();
    });

    it('el eco del servidor manda: pastilla enlaza a la ficha y titula con el nombre de empresa', async () => {
        chatWithPortfolio.mockResolvedValue({
            success: true, message: 'Respuesta', citations: [],
            context: { label: 'ASTS', ticker: 'ASTS', company_name: 'AST SpaceMobile', company_resolved: true },
        });
        render(<GlobalBrain userId="u1" />);
        await open();
        fireEvent.change(screen.getByLabelText('Pregunta al cerebro'), { target: { value: '¿qué ves?' } });
        fireEvent.click(screen.getByRole('button', { name: 'Enviar pregunta' }));
        const pill = await screen.findByTestId('brain-page-context');
        await waitFor(() => expect(pill.getAttribute('title')).toBe('AST SpaceMobile'));
        expect(pill.getAttribute('href')).toBe('/research/ASTS');
    });

    it('respuesta de conocimiento sin texto cae al mensaje del backend, no a un hueco', async () => {
        askKnowledge.mockResolvedValue({ answers: [], message: 'Sin datos guardados para ese autor', status: 'sin_datos' });
        await openDoctrine('/knowledge', { scope: 'library' }, 'Pregunta válida');
        fireEvent.click(screen.getByRole('button', { name: 'Enviar pregunta' }));
        await screen.findByText('Sin datos guardados para ese autor');
        // El texto plano de la burbuja es lo que se copia: si la caída al
        // mensaje del backend se rompe, el portapapeles llevaría un hueco.
        fireEvent.click(screen.getByRole('button', { name: /Copiar/ }));
        await waitFor(() => expect(writeText).toHaveBeenCalledWith('Sin datos guardados para ese autor'));
    });

    it('análisis estructurado: el aviso de espera dice que se está preparando el análisis', async () => {
        let release: (v: unknown) => void = () => {};
        askKnowledge.mockReturnValue(new Promise((res) => { release = res; }));
        await openDoctrine('/inversores/cartas', { scope: 'letters', authors: ['Buffett'] }, '¿Tesis?');
        fireEvent.click(screen.getByText('Autor y análisis'));
        fireEvent.click(screen.getByRole('checkbox'));
        fireEvent.click(screen.getByRole('button', { name: 'Enviar pregunta' }));
        const waiting = await screen.findByText(/Preparando el análisis/, { selector: 'span[aria-hidden="true"]' });
        expect(waiting).toBeVisible();
        expect(screen.getByText(/Preparando el análisis/, { selector: 'span.sr-only' })).toBeInTheDocument();
        await act(async () => release({ analysis: null, answers: [], message: 'listo', status: 'ok' }));
        await waitFor(() => expect(screen.queryAllByText(/Preparando el análisis/)).toHaveLength(0));
    });

    it('análisis estructurado: la respuesta se pinta como texto de secciones, no JSON', async () => {
        askKnowledge.mockResolvedValue({
            analysis: {
                tesis: [{ nombre: 'Tesis', text: 'Comprar calidad', citation: { quote: 'cita', author: 'Buffett', title: 'Carta 1984', page_number: 3 } }],
                error: { text: 'Si cambia el moat', citation: { quote: 'cita', author: null, title: 'Carta 1990', page_number: null } },
                probabilidades: '60/40', escenarios: [{ nombre: 'Base', probabilidad: 60, disparador: 'nada' }],
                modelos: [{ text: 'Círculo de competencia', citation: { quote: 'cita', author: 'Buffett', title: 'Carta 1996', page_number: 1 } }],
                no_se: ['el timing'], aviso: 'No es recomendación.',
            },
            answers: [], message: '', status: 'ok',
        });
        await openDoctrine('/inversores/cartas', { scope: 'letters', authors: ['Buffett'] }, '¿Tesis de Buffett?');
        fireEvent.click(screen.getByText('Autor y análisis'));
        fireEvent.click(screen.getByRole('checkbox'));
        fireEvent.click(screen.getByRole('button', { name: 'Enviar pregunta' }));
        await screen.findByText(/Comprar calidad/);
        // El checkbox de análisis viaja como modo 'analisis' en la llamada.
        expect(askKnowledge.mock.calls[0][3]).toBe('analisis');
        // Lo copiable es el texto plano del análisis (analysisToText), no el JSON.
        fireEvent.click(screen.getByRole('button', { name: /Copiar/ }));
        await waitFor(() => expect(writeText).toHaveBeenCalledWith(expect.stringContaining('Comprar calidad')));
        expect(writeText.mock.calls[0][0]).toContain('Si cambia el moat');
    });

    it('does not send a Library question when Ctrl+Enter commits an IME candidate', async () => {
        askKnowledge.mockResolvedValue({ answers: [], message: 'ok', status: 'ok' });
        await openDoctrine('/knowledge', { scope: 'library' }, 'かぶのリスク');
        const box = screen.getByLabelText('Pregunta al cerebro');
        expect(fireEvent.keyDown(box, { key: 'Enter', ctrlKey: true, isComposing: true })).toBe(true);
        expect(askKnowledge).not.toHaveBeenCalled();
        expect(box).toHaveValue('かぶのリスク');
        fireEvent.change(box, { target: { value: '株のリスク' } });
        fireEvent.keyDown(box, { key: 'Enter', ctrlKey: true });
        await waitFor(() => expect(askKnowledge).toHaveBeenCalledOnce());
    });

    it('Ctrl+Enter en el área de conocimiento envía la pregunta; Enter solo no', async () => {
        askKnowledge.mockResolvedValue({ answers: [], message: 'ok', status: 'ok' });
        await openDoctrine('/knowledge', { scope: 'library' }, 'Pregunta válida');
        const area = screen.getByLabelText('Pregunta al cerebro');
        fireEvent.keyDown(area, { key: 'Enter' });
        expect(askKnowledge).not.toHaveBeenCalled();
        fireEvent.keyDown(area, { key: 'Enter', ctrlKey: true });
        await waitFor(() => expect(askKnowledge).toHaveBeenCalled());
        // Sin el checkbox de análisis marcado, el modo viaja como 'respuesta'.
        expect(askKnowledge.mock.calls[0][3]).toBe('respuesta');
    });

    it('pastilla sin destino navegable: texto, no enlace (eco sin ticker ni página)', async () => {
        pathname = '/ruta-sin-contexto';
        chatWithPortfolio.mockResolvedValue({
            success: true, message: 'Respuesta', citations: [],
            context: { label: 'Conversación', ticker: null, company_name: null, company_resolved: false },
        });
        render(<GlobalBrain userId="u1" />);
        await open();
        fireEvent.change(screen.getByLabelText('Pregunta al cerebro'), { target: { value: '¿qué ves?' } });
        fireEvent.click(screen.getByRole('button', { name: 'Enviar pregunta' }));
        const pill = await screen.findByTestId('brain-page-context');
        await waitFor(() => expect(pill.textContent).toContain('Conversación'));
        expect(pill.tagName).toBe('SPAN');
        expect(pill.getAttribute('href')).toBeNull();
    });

    it('el markdown de las respuestas pinta encabezados, listas y negritas con sus clases', async () => {
        window.sessionStorage.setItem(brainStorageKey('u1'), JSON.stringify([
            { role: 'assistant', content: '### Título de sección\n- punto uno\n- punto dos\n\n**conclusión**' },
        ]));
        render(<GlobalBrain userId="u1" />);
        await open();
        const h3 = await screen.findByText('Título de sección');
        expect(h3.tagName).toBe('H3');
        expect(h3.className).toContain('font-bold');
        expect(screen.getByText('punto uno').tagName).toBe('LI');
        expect(screen.getByText('conclusión').tagName).toBe('STRONG');
    });
    it('copies the known Library notice in the same language as the displayed answer', async () => {
        askKnowledge.mockResolvedValue({ answers: [], retrieval: 'solo_texto', status: 'sin_datos',
            message: 'No hay fragmentos de la biblioteca para esta pregunta.' });
        await openDoctrine('/knowledge', { scope: 'library' }, 'Synthetic question', 'en');
        fireEvent.click(screen.getByRole('button', { name: 'Send question' }));
        const shown = 'There are no library passages for this question.';
        expect(await screen.findByText(shown)).toBeVisible();
        fireEvent.click(screen.getByRole('button', { name: 'Copy' }));
        await waitFor(() => expect(writeText).toHaveBeenCalledWith(shown));
    });

    it('does not copy whitespace in place of the existing no-data notice', async () => {
        askKnowledge.mockResolvedValue({ answers: [], retrieval: 'solo_texto', status: 'sin_datos', message: ' \n ' });
        await openDoctrine('/knowledge', { scope: 'library' }, 'Pregunta fixture');
        fireEvent.click(screen.getByRole('button', { name: 'Enviar pregunta' }));
        expect(await screen.findByText('La biblioteca no tiene datos sobre eso.')).toBeVisible();
        fireEvent.click(screen.getByRole('button', { name: 'Copiar' }));
        await waitFor(() => expect(writeText).toHaveBeenCalledWith('La biblioteca no tiene datos sobre eso.'));
    });

});
