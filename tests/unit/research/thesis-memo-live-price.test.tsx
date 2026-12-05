import React from 'react';
import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
vi.mock('@/components/research/ThesisHumanInputForm', () => ({ default: () => null }));
vi.mock('@/components/research/ThesisInvalidationRulesForm', () => ({ default: () => null }));
vi.mock('@/components/research/ThesisDebatePanel', () => ({ default: () => null }));
vi.mock('@/components/research/ThesisMarkdownPager', () => ({ default: () => null }));
vi.mock('@/components/GlossaryTerm', () => ({ GlossaryTerm: ({ children }: { children: React.ReactNode }) => <>{children}</> }));
import ThesisMemo from '@/components/research/ThesisMemo';
import type { ResearchThesis } from '@/lib/actions/research.actions';
import { periodEn, provenanceBasis } from '@/lib/research/provenance-groups';
import { thesisEps, thesisMoney } from '@/lib/research/thesis-number-format';
import { thesisScenarioDisplay } from '@/lib/research/listed-share-values';


const thesis = {
  id: 1, company_id: 1, version: 3, status: 'published', rating: 'buy',
  thesis_markdown: '', executive_summary: '', hypothesis: '', narrative_sections: [],
  catalysts: [], invalidation_criteria: [],
  current_price: '355.58', bear_value: '300', base_value: '400', bull_value: '500', expected_value: '410',
  margin_of_safety: '0.1', data_confidence_score: 80, source_coverage_score: 80,
  red_team_score: 80, valuation_risk_score: 80, created_at: '2026-10-19T06:54:00Z',
  inputs_provenance: [],
} as unknown as ResearchThesis;

describe('memorando: precio al generar junto al precio vivo', () => {
  it('etiqueta el precio guardado y muestra el vivo al lado', () => {
    render(<ThesisMemo thesis={thesis} currency="USD" ticker="AAPL" model={{ publishable: true }} livePrice={345.33} />);
    expect(screen.getByText('Precio al generar')).toBeInTheDocument();
    expect(screen.getByText(/^hoy\s345,33\sUS\$$/)).toBeInTheDocument();
    expect(screen.queryByText('Precio del modelo')).not.toBeInTheDocument();
  });
  it('sin precio vivo no inventa ninguno', () => {
    render(<ThesisMemo thesis={thesis} currency="USD" ticker="AAPL" model={{ publishable: true }} livePrice={null} />);
    expect(screen.getByText('Precio al generar')).toBeInTheDocument();
    expect(screen.queryByText(/hoy\s/)).not.toBeInTheDocument();
  });
  it('en inglés', () => {
    render(<ThesisMemo thesis={thesis} currency="USD" ticker="AAPL" model={{ publishable: true }} livePrice={345.33} locale="en" />);
    expect(screen.getByText('Price at generation')).toBeInTheDocument();
    expect(screen.getByText(/today \$345\.33/)).toBeInTheDocument();
  });
});
