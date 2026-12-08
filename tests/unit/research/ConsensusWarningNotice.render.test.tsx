import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { createTranslator } from '@/lib/i18n/translate';

vi.mock('@/lib/i18n/server', () => ({
    getT: async () => createTranslator('es'),
    getFormat: async () => ({
        formatPrice: (value: number, currency: string) => `${value} ${currency}`,
        formatPercent: (value: number) => `${Math.round(value * 100)} %`,
    }),
}));

import { ConsensusWarningNotice } from '@/components/research/ConsensusWarningNotice';
import { CONSENSUS_WARNING_CODE } from '@/lib/research/consensus-warning';
import enResearch from '@/lib/i18n/messages/en/research.json';
import esResearch from '@/lib/i18n/messages/es/research.json';

const warning = { code: CONSENSUS_WARNING_CODE, our_value: 238.55, consensus: 41.59, gap_pct: 4.7355, target_low: 29, target_high: 64 };
const basis = (w: object) => ({ consensus_check: { warning: w } });
const show = async (valuationBasis: unknown, currency = 'USD') =>
    render(await ConsensusWarningNotice({ valuationBasis, currency }));

describe('ConsensusWarningNotice', () => {
    it('muestra la cifra del consenso, el gap y el rango en español claro', async () => {
        await show(basis(warning));
        expect(screen.getByRole('note')).toHaveAttribute('data-testid', 'consensus-warning');
        expect(screen.getByText('Los analistas ven un valor muy distinto')).toBeInTheDocument();
        expect(screen.getByText(/238.55 USD\) es un 474 % mayor que la media de los analistas \(41.59 USD\)/)).toBeInTheDocument();
        expect(screen.getByText(/de 29 USD a 64 USD/)).toBeInTheDocument();
        expect(screen.getByText(/La tesis sigue publicada y no hemos cambiado el valor/)).toBeInTheDocument();
        expect(screen.queryByText(/research\.consensusWarning/)).toBeNull();
    });

    it('valor por debajo del consenso usa "menor"', async () => {
        await show(basis({ ...warning, our_value: 20, gap_pct: -0.5 }));
        expect(screen.getByText(/es un 50 % menor que la media/)).toBeInTheDocument();
    });

    it('sin rango no pinta la línea del rango', async () => {
        await show(basis({ ...warning, target_low: null, target_high: null }));
        expect(screen.queryByText(/rango de objetivos/)).toBeNull();
        expect(screen.getByText(/mayor que la media/)).toBeInTheDocument();
    });

    it.each([null, undefined, {}, basis({ ...warning, code: 'otro' }), basis({ ...warning, consensus: null })])(
        'sin aviso válido (%j) no renderiza nada',
        async (input) => {
            const { container } = await show(input);
            expect(container).toBeEmptyDOMElement();
        },
    );

    it('usa la unidad del valor guardado (GBP) aunque la ficha esté en GBp', async () => {
        await show({ value_currency: 'GBP', ...basis({ ...warning, our_value: 2.39, consensus: 0.42, target_low: 0.3, target_high: 0.64 }) }, 'GBp');
        expect(screen.getByText(/2.39 GBP/)).toBeInTheDocument();
        expect(screen.getByText(/0.42 GBP/)).toBeInTheDocument();
        expect(screen.getByText(/de 0.3 GBP a 0.64 GBP/)).toBeInTheDocument();
        expect(screen.queryByText(/GBp/)).toBeNull();
    });

    it('sin value_currency cae a la divisa de la ficha', async () => {
        await show({ value_currency: '  ', ...basis(warning) }, 'EUR');
        expect(screen.getByText(/238.55 EUR/)).toBeInTheDocument();
    });

    it('las claves existen en es y en', () => {
        for (const messages of [esResearch, enResearch]) {
            const w = messages.consensusWarning as Record<string, string>;
            for (const k of ['title', 'above', 'below', 'range', 'caution']) expect(w[k].length).toBeGreaterThan(0);
            expect(w.above).toContain('{ours}');
            expect(w.below).toContain('{gap}');
            expect(w.range).toContain('{low}');
        }
    });
});
