import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { LiveThesisDecisionCard } from '@/components/research/LiveThesisDecisionCard';
import { ThesisDecisionCard } from '@/components/research/ThesisDecisionCard';
import type { ExtendedQuote } from '@/lib/market/extended-quote';

const thesis = {
    version: 3,
    status: 'published',
    created_at: '2026-12-01T10:00:00Z',
    rating: 'buy',
    expected_value: '500',
    current_price: '506.24',
    base_value: '480',
    margin_of_safety: '-0.0125',
    catalysts: [],
    invalidation_criteria: [],
};
const props = { thesis, model: { publishable: true }, currency: 'USD', locale: 'es' as const };
const quote = (over: Partial<ExtendedQuote>) => Promise.resolve({ status: 'ok', price: 468.12, currency: 'USD', ...over } as ExtendedQuote);

async function renderLive(q: Promise<ExtendedQuote | null> | undefined, overrides: Record<string, unknown> = {}) {
    const element = await LiveThesisDecisionCard({ ...props, ...overrides, quote: q } as Parameters<typeof LiveThesisDecisionCard>[0]);
    render(element);
    return screen.getByTestId('thesis-decision-card');
}

describe('LiveThesisDecisionCard: misma cotizacion que la cabecera', () => {
    it('promesa con precio vivo: «Precio actual» es el vivo y el margen se recalcula con el', async () => {
        const card = await renderLive(quote({}));
        const cell = screen.getByText('Precio actual').closest('div');
        expect(cell).toHaveTextContent(/468,12/);
        expect(cell).not.toHaveTextContent(/506,24/);
        expect(card).toHaveTextContent(/6,4/);
    });

    it('cotizacion no disponible: rotula el precio y el margen como de la tesis, con fecha', async () => {
        const card = await renderLive(quote({ status: 'unavailable' }));
        expect(card).not.toHaveTextContent('Precio actual');
        expect(card).not.toHaveTextContent(/468,12/);
        expect(card).toHaveTextContent(/Precio al /);
        expect(card).toHaveTextContent(/Margen al /);
        expect(card).toHaveTextContent(/506,24/);
    });

    it('promesa null o ausente: mismo rotulo de tesis, nunca «Precio actual»', async () => {
        for (const q of [Promise.resolve(null), undefined]) {
            const card = await renderLive(q);
            expect(card).not.toHaveTextContent('Precio actual');
            expect(card).toHaveTextContent(/Precio al /);
            document.body.innerHTML = '';
        }
    });

    it('cotizacion sin precio o sin divisa no cuenta como viva', async () => {
        const card = await renderLive(quote({ price: null }));
        expect(card).not.toHaveTextContent('Precio actual');
        document.body.innerHTML = '';
        const card2 = await renderLive(quote({ currency: null }));
        expect(card2).not.toHaveTextContent('Precio actual');
    });
});

describe('ThesisDecisionCard: precio vivo con valor esperado no valido', () => {
    it('V <= 0 con precio vivo: el margen es N/D, nunca el margen de la tesis junto al precio vivo', () => {
        const bad = { ...thesis, expected_value: '0', margin_of_safety: '-0.0125' };
        render(<ThesisDecisionCard thesis={bad} model={{ publishable: true }} currency="USD" locale="es" livePrice={{ price: 468.12, currency: 'USD' }} />);
        const card = screen.getByTestId('thesis-decision-card');
        const marginCell = screen.getByText('Margen de seguridad').closest('div');
        expect(card).toHaveTextContent(/468,12/);
        expect(marginCell).toHaveTextContent('N/D');
        expect(marginCell).not.toHaveTextContent(/1,3/);
    });
});
