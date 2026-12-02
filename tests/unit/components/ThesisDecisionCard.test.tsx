import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { ThesisDecisionCard } from '@/components/research/ThesisDecisionCard';

const thesis = {
    version: 3,
    status: 'published',
    created_at: '2026-12-01T10:00:00Z',
    rating: 'buy',
    expected_value: '120',
    current_price: '100',
    base_value: '110',
    margin_of_safety: '0.1667',
    catalysts: [{ label: 'Resultados', date: '2027-01-28' }],
    invalidation_criteria: ['Margen bruto < 40 %'],
};

describe('ThesisDecisionCard', () => {
    it('resume veredicto, valor esperado, margen, catalizadores e invalidación', () => {
        render(<ThesisDecisionCard thesis={thesis} model={{ publishable: true }} currency="USD" locale="es" />);
        const card = screen.getByTestId('thesis-decision-card');
        expect(card).toHaveTextContent('Resumen de decisión');
        expect(card).toHaveTextContent('compra');
        expect(card).toHaveTextContent(/120,00/);
        expect(card).toHaveTextContent(/100,00/);
        expect(card).toHaveTextContent('Resultados');
        expect(card).toHaveTextContent('Margen bruto < 40 %');
        const link = screen.getByRole('link', { name: /Cómo acertamos/ });
        expect(link).toHaveAttribute('href', '/track-record');
    });

    it('muestra el enlace a /track-record localizado en inglés', () => {
        render(<ThesisDecisionCard thesis={thesis} model={{ publishable: true }} currency="USD" locale="en" />);
        const link = screen.getByRole('link', { name: /How we did/ });
        expect(link).toHaveAttribute('href', '/track-record');
    });

    it('no pinta un borrador sin auditar ni una tesis sin cifras publicables', () => {
        const { container } = render(
            <ThesisDecisionCard thesis={{ ...thesis, status: 'draft' }} model={{ publishable: true }} currency="USD" />,
        );
        expect(container).toBeEmptyDOMElement();
        const { container: withheld } = render(
            <ThesisDecisionCard thesis={thesis} model={{ publishable: false }} currency="USD" />,
        );
        expect(withheld).toBeEmptyDOMElement();
    });

    it('el enlace a /track-record mide 44px en móvil (min-h-11 como token exacto)', () => {
        render(<ThesisDecisionCard thesis={thesis} model={{ publishable: true }} currency="USD" locale="es" />);
        const link = screen.getByRole('link', { name: /Cómo acertamos/ });
        expect(link.className.split(/\s+/)).toContain('min-h-11');
        expect(link.className.split(/\s+/)).toContain('sm:min-h-0');
    });
});
