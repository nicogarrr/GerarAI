// Preflight behavior is covered in ai/AiAvailabilityNotice.test.tsx.
vi.mock('@/components/ai/AiAvailabilityNotice', () => ({
    useAiAvailability: () => ({ canStart: true, refresh: async () => true }),
    AiAvailabilityNotice: () => null,
}));
import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('react-markdown', () => ({
    default: ({ children }: { children: string }) => <div data-testid="md">{children}</div>,
}));
vi.mock('next/navigation', () => ({ useSearchParams: () => new URLSearchParams(), usePathname: () => '/portfolio' }));
vi.mock('@/lib/actions/knowledge-chat.actions', () => ({ askKnowledge: vi.fn(), askKnowledgeResult: vi.fn() }));
vi.mock('@/lib/actions/brain.actions', () => ({ chatWithPortfolio: vi.fn() }));
vi.mock('@/lib/research/assistant-actions', () => ({ askResearchAssistantAction: vi.fn() }));

import { GlobalBrain } from '@/components/brain/GlobalBrain';
import { brainStorageKey } from '@/lib/brain/conversation';

beforeEach(() => {
    Element.prototype.scrollTo = vi.fn() as unknown as typeof Element.prototype.scrollTo;
    window.sessionStorage.clear();
});

async function openPanel() {
    render(<GlobalBrain userId="u1" />);
    fireEvent(window, new CustomEvent('gerarai:open-brain'));
    await screen.findByRole('dialog', { name: 'Cerebro GerarAI' }, { timeout: 10000 });
}

describe('GlobalBrainPanel: acciones propuestas y confianza', () => {
    it('muestra la confianza junto a la respuesta y las acciones como enlaces, botones o texto', async () => {
        const messages = [
            { role: 'assistant', content: 'Saludo' },
            { role: 'user', content: '¿Qué hago con AAPL?' },
            {
                role: 'assistant',
                content: 'Respuesta con datos',
                confidence: 0.72,
                proposedActions: [
                    { label: 'Crear la primera tesis para AAPL', href: '/research/AAPL/tesis', panelAction: null },
                    { label: 'Pregunta por un ticker', href: null, panelAction: 'focus-ticker' },
                    { label: 'Ingerir hechos financieros SEC/FMP antes de sacar conclusiones cuantitativas', href: null, panelAction: null },
                ],
            },
        ];
        window.sessionStorage.setItem(brainStorageKey('u1'), JSON.stringify(messages));
        await openPanel();
        await screen.findByText('Respuesta con datos');

        // La confianza va junto a la respuesta que la genera, no suelta.
        expect(screen.getByText(/Confianza de esta respuesta: 72\s?%/)).toBeInTheDocument();
        expect(screen.getByText('Acciones sugeridas')).toBeInTheDocument();
        // Con destino: enlace real a la página de tesis.
        const thesisLink = screen.getByRole('link', { name: 'Crear la primera tesis para AAPL' });
        expect(thesisLink).toHaveAttribute('href', '/research/AAPL/tesis');
        // Acción local del panel: botón que abre el selector de ticker.
        expect(screen.getByRole('button', { name: 'Pregunta por un ticker' })).toBeInTheDocument();
        // Sin destino: texto, nunca botón muerto, con la nota explícita.
        expect(screen.getByText(/Ingerir hechos financieros SEC\/FMP/)).toBeInTheDocument();
        expect(screen.getByText(/Sin acción directa en el panel/)).toBeInTheDocument();
        expect(screen.queryByRole('button', { name: /Ingerir hechos financieros/ })).not.toBeInTheDocument();
        expect(screen.queryByRole('link', { name: /Ingerir hechos financieros/ })).not.toBeInTheDocument();
    });

    it('la acción de preguntar por un ticker abre y enfoca el selector de la cabecera', async () => {
        const messages = [
            { role: 'assistant', content: 'Saludo' },
            { role: 'user', content: '¿Qué hago?' },
            {
                role: 'assistant',
                content: 'Respuesta',
                proposedActions: [{ label: 'Pregunta por un ticker', href: null, panelAction: 'focus-ticker' }],
            },
        ];
        window.sessionStorage.setItem(brainStorageKey('u1'), JSON.stringify(messages));
        await openPanel();
        await screen.findByText('Respuesta');

        fireEvent.click(screen.getByRole('button', { name: 'Pregunta por un ticker' }));
        const tickerInput = await screen.findByLabelText('Ticker de la guía de investigación');
        // El foco llega tras el pintado del selector (setTimeout 0 del panel).
        await new Promise((resolve) => setTimeout(resolve, 10));
        expect(document.activeElement).toBe(tickerInput);
    });

    it('al reabrir, la respuesta conserva su vista consultada y sus riesgos', async () => {
        const messages = [
            { role: 'assistant', content: 'Saludo' },
            { role: 'user', content: '¿Qué hago con AAPL?' },
            {
                role: 'assistant',
                content: 'Respuesta con contexto',
                viewUsed: false,
                viewLabel: 'AAPL · Valoración',
                risks: [
                    { kind: 'concentracion', detail: 'Peso alto en una posición' },
                    { kind: 'concentracion', detail: 'La valoración depende de un solo escenario' },
                ],
            },
        ];
        window.sessionStorage.setItem(brainStorageKey('u1'), JSON.stringify(messages));
        await openPanel();
        await screen.findByText('Respuesta con contexto');
        // La vista nombrada es la de la respuesta, no la página actual (/portfolio).
        expect(screen.getByTestId('brain-answer-view-status')).toHaveTextContent(
            'No se pudieron consultar los datos de AAPL · Valoración para esta respuesta.',
        );
        expect(screen.getByText('Riesgos de esta respuesta')).toBeInTheDocument();
        expect(screen.getByText('Peso alto en una posición')).toBeInTheDocument();
        expect(screen.getByText('La valoración depende de un solo escenario')).toBeInTheDocument();
    });

    it('sin confianza calculada no muestra número ni sección de acciones', async () => {
        const messages = [
            { role: 'assistant', content: 'Saludo' },
            { role: 'user', content: 'Hola' },
            { role: 'assistant', content: 'Respuesta sin confianza', confidence: 0, proposedActions: [] },
        ];
        window.sessionStorage.setItem(brainStorageKey('u1'), JSON.stringify(messages));
        await openPanel();
        await screen.findByText('Respuesta sin confianza');
        expect(screen.queryByText(/Confianza de esta respuesta/)).not.toBeInTheDocument();
        expect(screen.queryByText('Acciones sugeridas')).not.toBeInTheDocument();
    });
});
