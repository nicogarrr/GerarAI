import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { LiveThesisDecisionCard } from '@/components/research/LiveThesisDecisionCard';
import { ThesisDecisionCard } from '@/components/research/ThesisDecisionCard';
import type { CanonicalFairValue } from '@/lib/research/fair-value';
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
    decision_valuation: { expected_value: 500, currency: 'USD', share_basis: 'ordinary_share' as const, price: 506.24, price_currency: 'USD', price_as_of: '2026-11-30' },
    catalysts: [],
    invalidation_criteria: [],
};
const props = { thesis, ticker: 'MSFT', quoteSymbol: 'MSFT', model: { publishable: true }, currency: 'USD', locale: 'es' as const };
const quote = (over: Partial<ExtendedQuote>) => Promise.resolve({ ticker: 'MSFT', listing_symbol: 'MSFT', status: 'available', price: 468.12, currency: 'USD', timestamp: 1796148000, source: 'Yahoo Finance', session: 'regular', price_session: 'regular', ...over } as ExtendedQuote);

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

const fair = (over: Partial<CanonicalFairValue> = {}) => Promise.resolve<CanonicalFairValue>({
    value: 200, currency: 'EUR', ticker: 'MSFT', share_basis: 'ordinary_share', source: 'motor', label: 'Motor de valoración', publishable: true,
    as_of: '2026-11-27', thesis_version: null, stale: false, rule: null, reason: null, ...over,
});

describe('LiveThesisDecisionCard: comparación canónica', () => {
    it('usa la divisa canónica y no la del maestro al verificar/calcular el margen', async () => {
        await renderLive(quote({ price: 160, currency: 'EUR' }), { fairValue: fair() });
        expect(screen.getByText('Valor justo canónico').closest('div')).toHaveTextContent(/200,00 ?€/);
        expect(screen.getByText('Precio actual').closest('div')).toHaveTextContent(/160,00 ?€/);
        expect(screen.getByText('Margen de seguridad').closest('div')).toHaveTextContent(/20,0/);
    });

    it('con cotización de otra divisa muestra el precio con su unidad pero no publica margen', async () => {
        await renderLive(quote({}), { fairValue: fair({ stale: true }) });
        expect(screen.getByText('Precio actual').closest('div')).toHaveTextContent(/468,12/);
        expect(screen.getByText('Margen de seguridad').closest('div')).toHaveTextContent('N/D');
        expect(screen.getByTestId('thesis-decision-canonical-note')).toHaveTextContent('Desactualizado');
        expect(screen.getByTestId('thesis-decision-snapshot-note')).toHaveTextContent(/506,24/);
    });

    it('sin cotización y sin divisa canónica nunca asigna la divisa del maestro', async () => {
        await renderLive(undefined, { fairValue: fair({ currency: null }) });
        expect(screen.getByText('Valor justo canónico').closest('div')).toHaveTextContent('N/D');
        expect(screen.getByText('Margen de seguridad').closest('div')).toHaveTextContent('N/D');
    });

    it('no mezcla peniques y libras aunque coincidan al pasar a mayúsculas', async () => {
        await renderLive(quote({ price: 160, currency: 'GBp' }), { currency: 'GBP', fairValue: fair({ currency: 'GBP' }) });
        expect(screen.getByText('Margen de seguridad').closest('div')).toHaveTextContent('N/D');
    });

    it('una cotización sin prueba de origen o de fecha no se muestra como precio actual', async () => {
        const card = await renderLive(quote({ timestamp: null }));
        expect(card).not.toHaveTextContent('Precio actual');
    });
});

describe('ThesisDecisionCard: precio vivo con valor esperado no valido', () => {
    it('V <= 0 con precio vivo: el margen es N/D, nunca el margen de la tesis junto al precio vivo', () => {
        const bad = { ...thesis, decision_valuation: { ...thesis.decision_valuation, expected_value: 0 } };
        render(<ThesisDecisionCard thesis={bad} model={{ publishable: true }} currency="USD" locale="es" livePrice={{ price: 468.12, currency: 'USD', label: 'Precio actual' }} />);
        const card = screen.getByTestId('thesis-decision-card');
        const marginCell = screen.getByText('Margen de seguridad').closest('div');
        expect(card).toHaveTextContent(/468,12/);
        expect(marginCell).toHaveTextContent('N/D');
        expect(marginCell).not.toHaveTextContent(/1,3/);
    });
});


describe('decision comparison evidence', () => {
    it('legacy ordinary value and USD ADR quote do not produce a margin', async () => {
        const legacy = { ...thesis, decision_valuation: null, expected_value: '12', current_price: '70' };
        await renderLive(quote({ ticker: 'BABA', listing_symbol: 'BABA', price: 70 }), { thesis: legacy, ticker: 'BABA', quoteSymbol: 'BABA' });
        expect(screen.getByText('Valor esperado').closest('div')).toHaveTextContent('N/D');
        expect(screen.getByText('Margen de seguridad').closest('div')).toHaveTextContent('N/D');
        expect(screen.getByText('Precio actual').closest('div')).toHaveTextContent(/70,00/);
    });

    it('uses source-issued ADR value with matched listing and leaves the historical price date intact', async () => {
        const adr = { ...thesis, expected_value: '12', decision_valuation: { expected_value: 96, currency: 'USD', share_basis: 'adr', price: 72, price_currency: 'USD', price_as_of: '2026-11-30' } };
        await renderLive(quote({ ticker: 'BABA', listing_symbol: 'BABA', price: 70 }), { thesis: adr, ticker: 'BABA', quoteSymbol: 'BABA' });
        expect(screen.getByText('Valor esperado').closest('div')).toHaveTextContent(/96,00/);
        expect(screen.getByText('Margen de seguridad').closest('div')).toHaveTextContent(/27,1/);
        expect(screen.getByTestId('thesis-decision-snapshot-note')).toHaveTextContent(/30 nov.*72,00.*25,0/);
    });

    it('same currency without a verified canonical share basis cannot publish a margin', async () => {
        await renderLive(quote({ price: 160, currency: 'EUR' }), { fairValue: fair({ share_basis: null }) });
        expect(screen.getByText('Margen de seguridad').closest('div')).toHaveTextContent('N/D');
    });

    it('an alternate listing cannot authorize comparison even with the same currency', async () => {
        await renderLive(quote({ ticker: 'MSFT', listing_symbol: 'MSFT.NE', price: 160, currency: 'EUR' }), { fairValue: fair() });
        expect(screen.getByText('Cotización del listado').closest('div')).toHaveTextContent('N/D');
        expect(screen.getByText('Margen de seguridad').closest('div')).toHaveTextContent('N/D');
    });

    it('shows the delayed close with its date, never as current', async () => {
        const q = quote({ status: 'retrasado', session: 'cerrado', price_session: 'regular', price: 160, currency: 'EUR', regular_close_timestamp: 1796148000 });
        const card = await renderLive(q, { fairValue: fair() });
        expect(card).not.toHaveTextContent('Precio actual');
        expect(card).toHaveTextContent(/cierre.*1 dic.*retras/i);
        expect(card).toHaveTextContent(/160,00 ?€/);
        expect(screen.getByText('Margen de seguridad').closest('div')).toHaveTextContent(/20,0/);
    });
});
