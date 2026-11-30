// Preflight behavior is covered in ai/AiAvailabilityNotice.test.tsx.
vi.mock('@/components/ai/AiAvailabilityNotice', () => ({
    useAiAvailability: () => ({ canStart: true, refresh: async () => true }),
    AiAvailabilityNotice: () => null,
}));
import { act, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

vi.mock('next/navigation', () => ({ usePathname: () => '/inversores/biblioteca' }));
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
const trigger = () => screen.getByRole('button', { name: 'Abrir el cerebro' });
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

afterEach(() => { document.body.innerHTML = ''; });

describe('GlobalBrain: observador del contexto de biblioteca', () => {
    it('detecta un marcador que aparece dentro del #content actual', async () => {
        const host = main();
        document.body.appendChild(host);
        render(<GlobalBrain userId="u" />, { container: document.body.appendChild(document.createElement('div')) });
        await waitFor(() => expect(trigger()).not.toHaveAttribute('title', 'Pregunta a la biblioteca'));
        await act(async () => { host.appendChild(marker()); });
        await waitFor(() => expect(trigger()).toHaveAttribute('title', 'Pregunta a la biblioteca'));
    });

    it('detecta el marcador aunque #content se sustituya por otro nodo en la misma ruta', async () => {
        const first = main();
        document.body.appendChild(first);
        render(<GlobalBrain userId="u" />, { container: document.body.appendChild(document.createElement('div')) });
        await waitFor(() => expect(trigger()).toBeInTheDocument());
        await act(async () => { first.remove(); });
        await act(async () => { document.body.appendChild(main(marker())); });
        await waitFor(() => expect(trigger()).toHaveAttribute('title', 'Pregunta a la biblioteca'));
    });

    it('detecta un marcador fuera de #content y su retirada posterior', async () => {
        document.body.appendChild(main());
        render(<GlobalBrain userId="u" />, { container: document.body.appendChild(document.createElement('div')) });
        const m = marker();
        await act(async () => { document.body.appendChild(m); });
        await waitFor(() => expect(trigger()).toHaveAttribute('title', 'Pregunta a la biblioteca'));
        await act(async () => { m.remove(); });
        await waitFor(() => expect(trigger()).not.toHaveAttribute('title', 'Pregunta a la biblioteca'));
    });

    it('sin #content en la página observa el body', async () => {
        render(<GlobalBrain userId="u" />, { container: document.body.appendChild(document.createElement('div')) });
        await act(async () => { document.body.appendChild(marker()); });
        await waitFor(() => expect(trigger()).toHaveAttribute('title', 'Pregunta a la biblioteca'));
    });

    it('al desmontar deja de observar (no reacciona a marcadores posteriores)', async () => {
        const spy = vi.spyOn(MutationObserver.prototype, 'disconnect');
        const view = render(<GlobalBrain userId="u" />, { container: document.body.appendChild(document.createElement('div')) });
        view.unmount();
        expect(spy).toHaveBeenCalled();
        spy.mockRestore();
    });
});
