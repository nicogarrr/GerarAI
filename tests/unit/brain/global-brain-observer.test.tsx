// Preflight behavior is covered in ai/AiAvailabilityNotice.test.tsx.
vi.mock('@/components/ai/AiAvailabilityNotice', () => ({
    useAiAvailability: () => ({ canStart: true, refresh: async () => true }),
    AiAvailabilityNotice: () => null,
}));
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

const routeState = vi.hoisted(() => ({ pathname: '/inversores/biblioteca' }));
vi.mock('next/navigation', () => ({ usePathname: () => routeState.pathname, useSearchParams: () => new URLSearchParams() }));
vi.mock('@/lib/actions/brain.actions', () => ({ chatWithPortfolio: vi.fn() }));
vi.mock('@/lib/research/assistant-actions', () => ({ askResearchAssistantAction: vi.fn() }));
vi.mock('@/lib/actions/knowledge-chat.actions', () => ({ askKnowledge: vi.fn(), askKnowledgeResult: vi.fn() }));
vi.mock('@/components/search/TickerSearchInput', () => ({ TickerSearchInput: () => null }));

import { GlobalBrain } from '@/components/brain/GlobalBrain';
import { BRAIN_LIBRARY_CONTEXT_ID } from '@/lib/brain/open-brain';

/**
 * El marcador de contexto de la Biblioteca lo pinta la página, que declara su
 * propio <main id="content">. Un cambio de query en la misma ruta puede
 * desmontar y volver a montar ese <main> (loading.tsx): el observador no puede
 * quedar enganchado a un nodo viejo.
 */
// Sin flotante cuyo título delate el contexto: se abre el panel (como hace
// el botón de cabecera, por evento) y se lee el contexto que declara.
const openAndReadContext = async () => {
    await act(async () => {});
    fireEvent(window, new CustomEvent('gerarai:open-brain'));
    const dialog = await screen.findByRole('dialog', { name: 'Cerebro GerarAI' }, { timeout: 10000 });
    const text = dialog.textContent ?? '';
    fireEvent.click(screen.getByRole('button', { name: 'Cerrar el cerebro' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    return text;
};
const marker = () => {
    const el = document.createElement('div');
    el.id = BRAIN_LIBRARY_CONTEXT_ID;
    el.setAttribute('data-scope', 'library');
    return el;
};
const main = (child?: HTMLElement) => {
    const el = document.createElement('main');
    el.id = 'content';
    if (child) el.appendChild(child);
    return el;
};

afterEach(() => { routeState.pathname = '/inversores/biblioteca'; document.body.innerHTML = ''; });
// jsdom no implementa Element.scrollTo (el panel lo usa al abrirse).
Element.prototype.scrollTo = vi.fn() as unknown as typeof Element.prototype.scrollTo;

describe('GlobalBrain: observador del contexto de biblioteca', () => {
    it('detecta un marcador que aparece dentro del #content actual', async () => {
        const host = main();
        document.body.appendChild(host);
        render(<GlobalBrain userId="u" />, { container: document.body.appendChild(document.createElement('div')) });
        expect(await openAndReadContext()).not.toContain('Biblioteca · Doctrina');
        await act(async () => { host.appendChild(marker()); });
        expect(await openAndReadContext()).toContain('Biblioteca · Doctrina');
    });

    it('actualiza el documento cuando el marcador conserva el mismo nodo', async () => {
        const m = marker();
        m.dataset.documentId = '71';
        m.dataset.documentTitle = 'Documento anterior';
        document.body.appendChild(main(m));
        render(<GlobalBrain userId="u" />);
        expect(await openAndReadContext()).toContain('Biblioteca: Documento anterior');
        await act(async () => {
            m.dataset.documentId = '72';
            m.dataset.documentTitle = 'Documento nuevo';
        });
        const updated = await openAndReadContext();
        expect(updated).toContain('Biblioteca: Documento nuevo');
        expect(updated).not.toContain('Documento anterior');
    });

    it('detecta el marcador aunque #content se sustituya por otro nodo en la misma ruta', async () => {
        const first = main();
        document.body.appendChild(first);
        render(<GlobalBrain userId="u" />, { container: document.body.appendChild(document.createElement('div')) });
        await act(async () => { first.remove(); });
        await act(async () => { document.body.appendChild(main(marker())); });
        expect(await openAndReadContext()).toContain('Biblioteca · Doctrina');
    });

    it('detecta un marcador fuera de #content y su retirada posterior', async () => {
        document.body.appendChild(main());
        render(<GlobalBrain userId="u" />, { container: document.body.appendChild(document.createElement('div')) });
        const m = marker();
        await act(async () => { document.body.appendChild(m); });
        expect(await openAndReadContext()).toContain('Biblioteca · Doctrina');
        await act(async () => { m.remove(); });
        expect(await openAndReadContext()).not.toContain('Biblioteca · Doctrina');
    });

    it('sin #content en la página observa el body', async () => {
        render(<GlobalBrain userId="u" />, { container: document.body.appendChild(document.createElement('div')) });
        await act(async () => { document.body.appendChild(marker()); });
        expect(await openAndReadContext()).toContain('Biblioteca · Doctrina');
    });

    it('al desmontar deja de observar (no reacciona a marcadores posteriores)', async () => {
        const spy = vi.spyOn(MutationObserver.prototype, 'disconnect');
        const view = render(<GlobalBrain userId="u" />, { container: document.body.appendChild(document.createElement('div')) });
        view.unmount();
        expect(spy).toHaveBeenCalled();
        spy.mockRestore();
    });

    it('fuera de /knowledge y /inversores no instala observador childList/subtree en document.body', async () => {
        routeState.pathname = '/inicio';
        const observeSpy = vi.spyOn(MutationObserver.prototype, 'observe');
        render(<GlobalBrain userId="u" />, { container: document.body.appendChild(document.createElement('div')) });
        await act(async () => {});
        const bodySubtreeCalls = observeSpy.mock.calls.filter(
            ([target, options]) => target === document.body && Boolean(options?.childList || options?.subtree),
        );
        expect(bodySubtreeCalls).toHaveLength(0);
        observeSpy.mockRestore();
    });
});
