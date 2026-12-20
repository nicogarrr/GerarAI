import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

vi.mock('@/components/research/ThesisHumanInputForm', () => ({ default: () => null }));
vi.mock('@/components/research/ThesisInvalidationRulesForm', () => ({ default: () => null }));
vi.mock('@/components/research/ThesisDebatePanel', () => ({ default: () => null }));
vi.mock('@/components/research/ThesisMarkdownPager', () => ({ default: () => null }));
vi.mock('@/components/research/ThesisNarrativePager', () => ({ default: () => null }));
vi.mock('@/components/GlossaryTerm', () => ({ GlossaryTerm: ({ children }: { children: React.ReactNode }) => <>{children}</> }));

import { fairValuePriceLine } from '@/components/research/CompanyTechnicalChart';
import { FairValueCard } from '@/components/research/FairValueCard';
import { ThesisDecisionCard } from '@/components/research/ThesisDecisionCard';
import ThesisMemo from '@/components/research/ThesisMemo';
import type { CanonicalFairValue } from '@/lib/research/fair-value';
import { assessSafetyMargin } from '@/lib/research/valuation-summary';
import type { ResearchThesis } from '@/lib/actions/research.actions';

/**
 * Coherencia cifra a cifra de la ficha (re-test 20-dic-2026): el mismo
 * valor justo y precio daban margen -71,6 % en la tarjeta, -41,6 % en el
 * gráfico (potencial (V-P)/P sin rotular) y veredictos que alternaban
 * «cara»/«precio incompleto». General para toda empresa: una sola
 * definición de margen (V-P)/V con la misma guarda en cabecera, gráfico
 * y decisión, y la base declarada escenario, no segundo valor justo.
 */
const reading: CanonicalFairValue = {
    value: 197, expected_value: 197, base_value: 180,
    source: 'tesis', label: 'Tesis publicada v3', publishable: true,
    as_of: '2026-12-01', thesis_version: 3, stale: false,
    rule: 'tesis_vigente', reason: null, currency: 'USD', share_basis: 'ordinary_share',
};

describe('ficha: misma métrica, mismo valor en cabecera, gráfico y decisión', () => {
    it('el margen canónico es (V-P)/V, no el potencial (V-P)/P', () => {
        const margin = assessSafetyMargin(338, 'USD', {
            value: 197, currency: 'USD', label: reading.label,
            as_of: reading.as_of, publishable: true, stale: false,
        }).value;
        expect(margin).not.toBeNull();
        expect(Math.round((margin as number) * 1000) / 10).toBe(-71.6);
        // El potencial del mismo par es otra cifra: no debe colarse como margen.
        expect(Math.round(((197 - 338) / 338) * 1000) / 10).toBe(-41.7);
    });

    it('la línea del gráfico rotula el margen canónico con su nombre', () => {
        const t = (key: string, vars?: Record<string, string | number>) =>
            key + (vars ? ` ${JSON.stringify(vars)}` : '');
        const fmt = { formatNumber: (v: number) => v.toFixed(1) };
        const line = fairValuePriceLine(197, 'Tesis publicada v3', -71.57, t as never, fmt as never);
        expect(line.label).toContain('research.chart.lineFairValueDistance');
        expect(line.label).toContain('-71.6');
        expect(line.axisLabelColor).toBe('downside');
    });

    it('la tarjeta no repite el esperado que ya es el titular y declara la base escenario', () => {
        render(<FairValueCard reading={reading} ticker="TEST" livePrice={338} liveCurrency="USD" />);
        expect(screen.getByTestId('fair-value-margin')).toHaveTextContent('-71,6 %');
        const baseLine = screen.getByTestId('fair-value-base-expected');
        expect(baseLine).toHaveTextContent(/Escenario base 180/);
        expect(baseLine).not.toHaveTextContent(/Esperado 197/);
    });

    it('la decisión retiene el margen bajo el suelo de señal, como la tarjeta', () => {
        const thesis = {
            version: 3, status: 'published', created_at: '2026-12-01T10:00:00Z',
            rating: 'expensive', expected_value: '100', current_price: '250',
            base_value: '90', margin_of_safety: '-1.5',
            decision_valuation: { expected_value: 100, currency: 'USD', share_basis: 'ordinary_share' as const, price: 250, price_currency: 'USD', price_as_of: '2026-11-30' },
            catalysts: [], invalidation_criteria: [],
        };
        render(<ThesisDecisionCard thesis={thesis} model={{ publishable: true }} currency="USD" locale="es"
            livePrice={{ price: 250, currency: 'USD', label: 'Precio actual' }}
            canonicalFairValue={{ ...reading, value: 100, expected_value: 100, base_value: 90 }} />);
        const card = screen.getByTestId('thesis-decision-card');
        // Ratio 0,4x: la tarjeta de valor justo retiene el margen; la
        // decisión no pinta «≤ -100 %» para la misma cifra y precio.
        expect(card).not.toHaveTextContent('≤ -100');
        expect(card).toHaveTextContent('N/D');
    });

    it('el memo no repite «precio incompleto» habiendo precio en pantalla', () => {
        const thesis = {
            id: 1, company_id: 1, version: 3, status: 'published', rating: 'incomplete_price',
            thesis_markdown: 'Texto.', executive_summary: 'Resumen archivado de la tesis.',
            current_price: '338', bear_value: '120', base_value: '180', bull_value: '260',
            expected_value: '197', margin_of_safety: '-0.716',
            data_confidence_score: 80, source_coverage_score: 80, red_team_score: 80,
            valuation_risk_score: 80, created_at: '2026-12-01T10:00:00Z',
            valuation_basis: { margin_of_safety_convention: 'discount_to_value_v1' },
        } as unknown as ResearchThesis;
        render(<ThesisMemo thesis={thesis} currency="USD" model={{ publishable: true }} />);
        expect(screen.queryByText(/precio incompleto/i)).not.toBeInTheDocument();
        expect(screen.getByText(/histórico, no el margen actual/)).toBeInTheDocument();
    });
});
