import React from 'react';
import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
vi.mock('@/components/research/ThesisHumanInputForm', () => ({ default: () => null }));
vi.mock('@/components/research/ThesisInvalidationRulesForm', () => ({ default: () => null }));
vi.mock('@/components/research/ThesisDebatePanel', () => ({ default: () => null }));
vi.mock('@/components/research/ThesisMarkdownPager', () => ({ default: () => null }));
vi.mock('@/components/GlossaryTerm', () => ({ GlossaryTerm: ({ children }: { children: React.ReactNode }) => <>{children}</> }));
import { thesisLiveQuote } from '@/lib/research/overview-market';
import { readFileSync } from 'node:fs';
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
    render(<ThesisMemo thesis={thesis} currency="USD" ticker="AAPL" model={{ publishable: true }} liveQuote={{ price: 345.33, kind: 'live', asOf: null }} />);
    expect(screen.getByText('Precio al generar')).toBeInTheDocument();
    expect(screen.getByText(/^hoy\s345,33\sUS\$$/)).toBeInTheDocument();
    expect(screen.queryByText('Precio del modelo')).not.toBeInTheDocument();
  });
  it('sin precio guardado usa la cotización de la ficha fechada, no N/D habiendo precio', () => {
    const sinPrecio = { ...thesis, current_price: null } as unknown as ResearchThesis;
    render(<ThesisMemo thesis={sinPrecio} currency="USD" ticker="AAPL" model={{ publishable: true }} liveQuote={{ price: 345.33, kind: 'close', asOf: '2026-12-04' }} />);
    expect(screen.getByText('345,33 US$')).toBeInTheDocument();
    expect(screen.getByText(/^cierre .*345,33\sUS\$$/)).toBeInTheDocument();
  });
  it('sin precio vivo no inventa ninguno', () => {
    render(<ThesisMemo thesis={thesis} currency="USD" ticker="AAPL" model={{ publishable: true }} liveQuote={null} />);
    expect(screen.getByText('Precio al generar')).toBeInTheDocument();
    expect(screen.queryByText(/hoy\s/)).not.toBeInTheDocument();
  });
  it('en inglés', () => {
    render(<ThesisMemo thesis={thesis} currency="USD" ticker="AAPL" model={{ publishable: true }} liveQuote={{ price: 345.33, kind: 'live', asOf: null }} locale="en" />);
    expect(screen.getByText('Price at generation')).toBeInTheDocument();
    expect(screen.getByText(/today \$345\.33/)).toBeInTheDocument();
  });
  it('un cierre se rotula con su fecha, nunca como hoy', () => {
    render(<ThesisMemo thesis={thesis} currency="USD" ticker="AAPL" model={{ publishable: true }} liveQuote={{ price: 345.33, kind: 'close', asOf: '2026-12-04' }} />);
    expect(screen.getByText(/^cierre .*345,33\sUS\$$/)).toBeInTheDocument();
    expect(screen.queryByText(/^hoy/)).not.toBeInTheDocument();
  });
  it('cierre sin fecha o precio no válido: no se muestra', () => {
    for (const q of [{ price: 345.33, kind: 'close' as const, asOf: null }, { price: 0, kind: 'live' as const, asOf: null }, { price: NaN, kind: 'live' as const, asOf: null }]) {
      const { unmount } = render(<ThesisMemo thesis={thesis} currency="USD" ticker="AAPL" model={{ publishable: true }} liveQuote={q} />);
      expect(screen.queryByText(/hoy|cierre/)).not.toBeInTheDocument();
      unmount();
    }
  });
  it('con price_as_of del modelo y cotización viva, ambos van separados por ·', () => {
    const t2 = { ...thesis, valuation_basis: { price_as_of: '2026-10-19' } } as unknown as ResearchThesis;
    render(<ThesisMemo thesis={t2} currency="USD" ticker="AAPL" model={{ publishable: true }} liveQuote={{ price: 345.33, kind: 'live', asOf: null }} />);
    expect(screen.getByText(/cotización al .* · hoy\s345,33/)).toBeInTheDocument();
  });
});

describe('thesisLiveQuote', () => {
  const mk = (price: unknown, priceKind: unknown, priceAsOf: unknown) => ({ quote: { price, priceKind, priceAsOf } }) as never;
  it('live, cierre fechado y descartes', () => {
    expect(thesisLiveQuote(mk(10, 'live', null))).toEqual({ price: 10, kind: 'live', asOf: null });
    expect(thesisLiveQuote(mk(10, 'close', '2026-12-04'))).toEqual({ price: 10, kind: 'close', asOf: '2026-12-04' });
    expect(thesisLiveQuote(mk(10, 'close', null))).toBeNull();
    expect(thesisLiveQuote(mk(10, null, null))).toBeNull();
    expect(thesisLiveQuote(mk(0, 'live', null))).toBeNull();
    expect(thesisLiveQuote(mk(NaN, 'live', null))).toBeNull();
    expect(thesisLiveQuote(null)).toBeNull();
  });
});

describe('cableado en la ficha', () => {
  it('la vista tesis pasa thesisLiveQuote(market) a ThesisMemo', () => {
    const src = readFileSync('app/(root)/research/[ticker]/page.tsx', 'utf8');
    expect(src).toMatch(/const thesisQuote = thesisLiveQuote\(await marketPromise\.catch\(\(\) => null\)\)/);
    expect(src).toMatch(/<ThesisMemo[^>]*[\s\S]*?liveQuote=\{thesisQuote\}/);
  });
});
