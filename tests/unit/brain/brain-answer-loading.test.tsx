// Esqueleto diferido del pintado markdown, observado a través del panel REAL:
// una única región role="status" ESTABLE dentro del diálogo, siempre montada
// y vacía, que se llena mientras haya burbujas esperando el chunk y se vacía
// al terminar. Conversación restaurada con DOS respuestas: varias burbujas
// cargando a la vez = UN anuncio. Renderizado en StrictMode: el doble montaje
// de efectos no duplica ni pierde el anuncio. SIN precalentar el chunk: la
// primera carga tarda de verdad y el estado de carga se puede observar.
vi.mock('@/components/ai/AiAvailabilityNotice', () => ({
    useAiAvailability: () => ({ canStart: true, refresh: async () => true }),
    AiAvailabilityNotice: () => null,
}));
vi.mock('next/navigation', () => ({ usePathname: () => '/portfolio', useSearchParams: () => new URLSearchParams() }));
vi.mock('@/lib/actions/knowledge-chat.actions', () => ({ askKnowledge: vi.fn(), askKnowledgeResult: vi.fn() }));
vi.mock('@/lib/actions/brain.actions', () => ({ chatWithPortfolio: vi.fn() }));
vi.mock('@/lib/research/assistant-actions', () => ({ askResearchAssistantAction: vi.fn() }));
vi.mock('@/components/search/TickerSearchInput', () => ({ TickerSearchInput: () => null }));
vi.mock('@/components/brain/BrainLibraryAnswer', () => ({ BrainLibraryAnswer: () => null }));
vi.mock('@/components/brain/BrainGuideAnswer', () => ({ BrainGuideAnswer: () => null }));
// Chunk de react-markdown RETENIDO hasta que el test lo suelta: la ventana de
// carga no depende de la latencia real de red/CPU (la suite con 27 workers en
// 2 GB hacía flaky cualquier espera basada en timing). remark-gfm queda real.
let releaseMarkdown: (() => void) | null = null;
vi.mock('react-markdown', async () => {
    await new Promise<void>((resolve) => { releaseMarkdown = resolve; });
    return await vi.importActual('react-markdown');
});

import { StrictMode } from 'react';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { GlobalBrain } from '@/components/brain/GlobalBrain';
import { brainStorageKey } from '@/lib/brain/conversation';

beforeEach(() => {
    // jsdom no implementa Element.scrollTo (el panel lo usa para ir al último mensaje).
    Element.prototype.scrollTo = vi.fn() as unknown as typeof Element.prototype.scrollTo;
    window.sessionStorage.clear();
    window.localStorage.clear();
});

describe('esqueleto diferido de las respuestas del Cerebro', () => {
    it('dos respuestas cargando: una sola región anuncia una vez y se vacía al pintar (StrictMode)', async () => {
        window.sessionStorage.setItem(brainStorageKey('u1'), JSON.stringify([
            { role: 'assistant', content: '**Primera** respuesta guardada' },
            { role: 'user', content: 'pregunta previa' },
            { role: 'assistant', content: '**Segunda** respuesta guardada' },
        ]));
        render(
            <StrictMode>
                <GlobalBrain userId="u1" />
            </StrictMode>,
        );
        fireEvent(window, new CustomEvent('gerarai:open-brain'));
        const dialog = await screen.findByRole('dialog', { name: 'Cerebro GerarAI' }, { timeout: 10000 });
        const status = within(dialog).getByRole('status');
        expect(within(dialog).getAllByRole('status').length).toBe(1);

        // Con el chunk retenido: el anuncio está presente y hay barras con
        // ancho intrínseco (la burbuja es shrink-to-fit: porcentajes sin base
        // medían 0 px reales a 320/390 — revisión independiente).
        await waitFor(() => expect(status.textContent).toBe('Cargando la respuesta'));
        await waitFor(() => expect(dialog.querySelectorAll('span.animate-pulse').length).toBeGreaterThanOrEqual(6));
        const wrapper = dialog.querySelector('span.animate-pulse')?.parentElement;
        expect(wrapper?.className).toContain('w-56');
        expect(wrapper?.className).toContain('max-w-full');

        // Al soltar el chunk se pintan las dos respuestas y la región estable
        // se vacía.
        expect(releaseMarkdown).not.toBeNull();
        releaseMarkdown!();
        await within(dialog).findByText('Primera', { exact: false }, { timeout: 30000 });
        await within(dialog).findByText('Segunda', { exact: false }, { timeout: 30000 });
        await waitFor(() => expect(status.textContent).toBe(''));
        await waitFor(() => expect(dialog.querySelector('span.animate-pulse')).toBeNull());
    }, 60000);
});
