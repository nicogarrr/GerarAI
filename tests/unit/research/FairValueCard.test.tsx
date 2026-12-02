import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { FairValueCard } from '@/components/research/FairValueCard';
import type { CanonicalFairValue } from '@/lib/research/fair-value';

const base: CanonicalFairValue = {
    value: 171.22,
    source: 'tesis',
    label: 'Tesis publicada v3',
    publishable: true,
    as_of: '2026-11-20',
    thesis_version: 3,
    stale: false,
    rule: 'tesis_vigente',
    reason: null,
    precedence: 'tesis publicada vigente > motor publicable > tesis antigua > motor orientativo',
    currency: 'USD',
};

describe('FairValueCard', () => {
    it('muestra la cifra canónica con procedencia, fecha y estado', () => {
        render(<FairValueCard reading={base} ticker="TEST" />);
        const card = screen.getByTestId('fair-value-card');
        expect(card).toHaveTextContent('Valor justo');
        expect(card).toHaveTextContent('171,22 US$');
        expect(card).toHaveTextContent('Tesis publicada v3');
        expect(card).toHaveTextContent('20 nov 2026');
        expect(card).toHaveTextContent('Publicable');
        expect(card).toHaveTextContent('Precedencia: tesis publicada vigente');
        expect(card).not.toHaveTextContent('Orientativo');
    });

    it('declara el motor orientativo como no publicable', () => {
        render(<FairValueCard reading={{
            ...base,
            value: 191.75,
            source: 'motor_orientativo',
            label: 'Motor de valoración (orientativo) · valor esperado',
            publishable: false,
        }} ticker="TEST" />);
        const card = screen.getByTestId('fair-value-card');
        expect(card).toHaveTextContent('191,75 US$');
        expect(card).toHaveTextContent('Orientativo, no publicable');
    });

    it('sin cifra publicable explica el motivo y los inputs que faltan', () => {
        render(<FairValueCard reading={{
            ...base,
            value: null,
            source: null,
            label: 'Sin valor justo',
            publishable: false,
            as_of: null,
            thesis_version: null,
            rule: null,
            reason: 'No hay tesis publicada y el motor no dio cifra.',
            missing_inputs: ['wacc', 'revenue'],
            currency: 'USD',
        }} ticker="TEST" />);
        const card = screen.getByTestId('fair-value-card');
        expect(card).toHaveTextContent('Sin valor justo publicable');
        expect(card).toHaveTextContent('No hay tesis publicada y el motor no dio cifra.');
        expect(card).toHaveTextContent('Faltan: WACC, ingresos');
        expect(card).not.toHaveTextContent('171,22');
    });

    it('una lectura fallida no se pinta como «sin dato»', () => {
        const { container } = render(<FairValueCard reading={null} ticker="TEST" />);
        expect(container).toBeEmptyDOMElement();
    });

    it('en inglés mantiene la procedencia y el formato inglés', () => {
        render(<FairValueCard locale="en" reading={{ ...base, value: 171.22 }} ticker="TEST" />);
        const card = screen.getByTestId('fair-value-card');
        expect(card).toHaveTextContent('Published thesis v3');
        expect(card).toHaveTextContent('$171.22');
        expect(card).toHaveTextContent('Publishable');
        expect(card).toHaveTextContent('current published thesis');
    });
});
