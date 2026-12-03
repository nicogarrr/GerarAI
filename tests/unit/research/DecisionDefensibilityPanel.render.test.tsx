import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { createTranslator } from '@/lib/i18n/translate';

vi.mock('@/lib/i18n/server', () => ({
    getT: async () => createTranslator('es'),
    getFormat: async () => ({
        formatDate: (value: string) => value,
        formatPrice: (value: number) => String(value),
        formatPercent: (value: number) => String(value),
        formatNumber: (value: number) => String(value),
    }),
}));

vi.mock('@/components/ui/panel', () => ({
    Panel: ({ title, description, children }: { title: string; description?: string; children: React.ReactNode }) => (
        <section><h2>{title}</h2><p>{description}</p>{children}</section>
    ),
}));

import { DecisionDefensibilityPanel } from '@/components/research/DecisionDefensibilityPanel';
import esResearch from '@/lib/i18n/messages/es/research.json';
import enResearch from '@/lib/i18n/messages/en/research.json';

const base = { thesis: {}, claimsCount: 0, currency: 'USD', ratingLabel: 'Atractiva', statusLabel: 'Publicada' };
const real = { label: 'Fin de contrato', date: '2027-03-31', source: 'usaspending' };
const inferred = { label: 'Resultados', date: '2027-01-27', source: 'sec_filing_cadence', estimated: true };

const show = async (thesis: object, modelPublishable: boolean) => {
    render(await DecisionDefensibilityPanel({ ...base, thesis, modelPublishable }));
};

describe('DecisionDefensibilityPanel: el veredicto se pinta con texto real, no con la clave', () => {
    it('defendible', async () => {
        await show({ catalysts: [real] }, true);
        expect(screen.getByText('Defendible')).toBeInTheDocument();
        expect(screen.getByText(/catalizador con fecha y fuente reales/)).toBeInTheDocument();
        expect(screen.queryByText(/research\.defensibility\./)).toBeNull();
    });

    it('parcial', async () => {
        await show({ catalysts: [inferred] }, true);
        expect(screen.getByText('Parcial')).toBeInTheDocument();
        expect(screen.getByText(/catalizadores son inferidos o faltan/)).toBeInTheDocument();
    });

    it('débil', async () => {
        await show({ catalysts: [real] }, false);
        expect(screen.getByText('Débil')).toBeInTheDocument();
        expect(screen.getByText(/no es publicable o no hay catalizadores verificables/)).toBeInTheDocument();
    });

    it('las 6 claves del veredicto existen en es y en (se leen por lookup literal)', () => {
        for (const messages of [esResearch, enResearch]) {
            const d = messages.defensibility as Record<string, string>;
            for (const k of ['strong', 'partial', 'weak', 'strongDetail', 'partialDetail', 'weakDetail']) {
                expect(typeof d[k]).toBe('string');
                expect(d[k].length).toBeGreaterThan(0);
            }
        }
    });
});
