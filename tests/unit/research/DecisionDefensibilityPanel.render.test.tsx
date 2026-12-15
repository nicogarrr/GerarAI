import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { createTranslator } from '@/lib/i18n/translate';

const { settings } = vi.hoisted(() => ({ settings: { locale: 'es' as 'es' | 'en' } }));

vi.mock('@/lib/i18n/server', () => ({
    getT: async () => createTranslator(settings.locale),
    getLocale: async () => settings.locale,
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

    it('las fuentes internas de catalizador se muestran con etiqueta legible', async () => {
        await show({
            catalysts: [
                { label: 'Resultados', date: '2027-01-27', source: 'earnings_calendar' },
                { label: 'Anuncio', date: '2027-02-01', source: 'official_catalyst' },
                { label: 'Fuente de terceros', date: '2027-02-02', source: 'constructor' },
            ],
        }, true);
        expect(screen.getByText(/calendario de resultados/)).toBeInTheDocument();
        expect(screen.getByText(/anuncio oficial/)).toBeInTheDocument();
        expect(screen.queryByText(/earnings_calendar/)).toBeNull();
        expect(screen.queryByText(/official_catalyst/)).toBeNull();
        expect(screen.getByText('constructor')).toBeInTheDocument();
    });

    it('localizes the confirmed state on the English catalyst row', async () => {
        settings.locale = 'en';
        try {
            await show({ catalysts: [{ label: 'Results', date: '2027-01-27', source: 'earnings_calendar', confirmed: true }] }, true);
            expect(screen.getByText('Results').closest('li')).toHaveTextContent(/earnings calendar.*confirmed/);
            expect(screen.queryByText(/confirmada/)).not.toBeInTheDocument();
        } finally {
            settings.locale = 'es';
        }
    });

    it('muestra todas las reglas de invalidación localizadas, sin corte silencioso ni clave cruda', async () => {
        const rules = [
            { metric: 'margen_seguridad_pct', operator: '<=', threshold: -10, description: 'Si cotiza cara, salgo' },
            { metric: 'precio', operator: '<', threshold: 42.5 },
            { metric: 'variacion_desde_tesis_pct', operator: '>', threshold: 30 },
            { metric: 'metrica:roic', operator: '<', threshold: 0.08 },
            'Pierde el contrato principal',
        ];
        await show({ invalidation_rules: rules, valuation_basis: { invalidation_rules_origin: 'user' } }, true);
        expect(screen.getByText(/margen de seguridad ≤ -10,00 %/)).toBeInTheDocument();
        expect(screen.getByText('Si cotiza cara, salgo')).toBeInTheDocument();
        expect(screen.getByText(/precio < 42,50/)).toBeInTheDocument();
        expect(screen.getByText(/variación desde la tesis > 30,00 %/)).toBeInTheDocument();
        expect(screen.getByText(/roic < 0,08/)).toBeInTheDocument();
        expect(screen.getByText('Pierde el contrato principal')).toBeInTheDocument();
        expect(screen.getByText('definidas por ti')).toBeInTheDocument();
        expect(screen.queryByText(/margen_seguridad_pct/)).toBeNull();
    });

    it('catalizadores pasados (jul/abr 2026) no se mezclan entre los próximos ni cuentan', async () => {
        await show({
            catalysts: [
                { label: 'Resultados de julio', date: '2026-07-01', source: 'earnings_calendar' },
                { label: 'Informe de abril', date: '2026-04-01', source: 'sec_filing_cadence', estimated: true },
                { label: 'Próximos resultados', date: '2999-01-27', source: 'earnings_calendar' },
            ],
        }, true);
        expect(screen.queryByText('Resultados de julio')).toBeNull();
        expect(screen.queryByText('Informe de abril')).toBeNull();
        expect(screen.getByText('Próximos resultados')).toBeInTheDocument();
        expect(screen.getByText(/Catalizadores reales/)).toHaveTextContent('(1)');
        expect(screen.getByText(/Catalizadores inferidos/)).toHaveTextContent('(0)');
    });

    it('fuentes de cadencia y datos que faltan se traducen, sin clave inglesa cruda', async () => {
        await show({
            catalysts: [
                { label: 'Próximo informe periódico', date: '2999-01-27', source: 'sec_filing_cadence', estimated: true },
                { label: 'Dividendo', date: '2999-02-01', source: 'dividend_cadence', estimated: true },
            ],
            missing_inputs: ['shares_diluted'],
        }, true);
        expect(screen.getByText(/cadencia de informes SEC/)).toBeInTheDocument();
        expect(screen.getByText(/cadencia de dividendos/)).toBeInTheDocument();
        expect(screen.queryByText(/sec_filing_cadence|dividend_cadence|shares_diluted/)).toBeNull();
        expect(screen.getByText(/Acciones diluidas/)).toBeInTheDocument();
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
