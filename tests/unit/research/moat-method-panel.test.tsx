import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { MoatMethodPanel } from '@/components/research/MoatPanel';
import type { ResearchMoat } from '@/lib/actions/research.actions';
import { createTranslator } from '@/lib/i18n/translate';

const ti = createTranslator('en');

const baseMoat: ResearchMoat = {
  ticker: 'TEST',
  status: 'partial_evidence',
  methodology: 'fixture methodology',
  moats: [],
};

const withMethod = (over: Partial<ResearchMoat> = {}): ResearchMoat => ({
  ...baseMoat,
  score_version: 'MOAT_EVIDENCE_V2',
  categories_total: 10,
  categories_evaluated: 2,
  aggregate: {
    strength: 55,
    comparable: true,
    method: 'Fixture aggregate method sentence.',
    evaluated_categories: ['switching_costs', 'scale_economies'],
    excluded_categories: [
      { type: 'network_effects', status: 'no_sourced_evidence' },
      { type: 'regulatory_barriers', status: 'only_low_tier_evidence' },
    ],
  },
  unevaluated_moats: [
    {
      type: 'network_effects', strength: null, trend: 'unknown', persistence: 'unproven',
      confidence: 0, status: 'no_sourced_evidence', evaluable: false,
      status_label: 'ninguna afirmación viva con evidencia vinculada',
      supporting_claim_ids: [], contradicting_claim_ids: [],
      evidence_for: [], evidence_against: [], evidence_to_review: [], trace: {},
    },
    {
      type: 'regulatory_barriers', strength: null, trend: 'unknown', persistence: 'unproven',
      confidence: 0, status: 'only_low_tier_evidence', evaluable: false,
      status_label: 'solo hay evidencia de fuentes sin fuente primaria identificada',
      supporting_claim_ids: [], contradicting_claim_ids: [],
      evidence_for: [], evidence_against: [], evidence_to_review: [], trace: {},
    },
  ],
  ...over,
});

describe('moat method panel shows the scoring policy next to the result', () => {
  it('renders score version, evaluated counts, aggregate and excluded categories with their backend reason', () => {
    render(<MoatMethodPanel moat={withMethod()} ti={ti} locale="en" />);
    expect(screen.getByText(/MOAT_EVIDENCE_V2/)).toBeInTheDocument();
    expect(screen.getByText(/2 of 10/)).toBeInTheDocument();
    expect(screen.getByText('55/100')).toBeInTheDocument();
    expect(screen.getByText(/Fixture aggregate method sentence\./)).toBeInTheDocument();
    expect(screen.getByText(/ninguna afirmación viva con evidencia vinculada/)).toBeInTheDocument();
    expect(screen.getByText(/solo hay evidencia de fuentes sin fuente primaria identificada/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /methodology/i })).toHaveAttribute('href', '/metodologia#moat-evidencia');
  });

  it('declares a null aggregate as not evaluable, never as 0/100', () => {
    render(<MoatMethodPanel moat={withMethod({
      status: 'not_evaluable',
      categories_evaluated: 0,
      aggregate: {
        strength: null, comparable: false, method: 'Fixture aggregate method sentence.',
        evaluated_categories: [],
        excluded_categories: [{ type: 'network_effects', status: 'no_sourced_evidence' }],
      },
    })} ti={ti} locale="en" />);
    expect(screen.queryByText('0/100')).not.toBeInTheDocument();
    expect(screen.getByText(/not evaluable/i)).toBeInTheDocument();
  });

  it('omits the panel for old payloads without method fields instead of inventing them', () => {
    const ui = render(<MoatMethodPanel moat={baseMoat} ti={ti} locale="en" />);
    expect(ui.container).toBeEmptyDOMElement();
    const uiNull = render(<MoatMethodPanel moat={null} ti={ti} locale="en" />);
    expect(uiNull.container).toBeEmptyDOMElement();
  });

  it('shows each unevaluated reason inside the item of the category it belongs to', () => {
    render(<MoatMethodPanel moat={withMethod()} ti={ti} locale="en" />);
    const items = screen.getAllByRole('listitem');
    const networkItem = items.find((item) => item.textContent?.includes('network effects'));
    const regulatoryItem = items.find((item) => item.textContent?.includes('regulatory barriers'));
    expect(networkItem).toBeDefined();
    expect(regulatoryItem).toBeDefined();
    expect(networkItem?.textContent).toContain('ninguna afirmación viva con evidencia vinculada');
    expect(networkItem?.textContent).not.toContain('solo hay evidencia de fuentes sin fuente primaria');
    expect(regulatoryItem?.textContent).toContain('solo hay evidencia de fuentes sin fuente primaria identificada');
    expect(regulatoryItem?.textContent).not.toContain('ninguna afirmación viva');
  });
});
