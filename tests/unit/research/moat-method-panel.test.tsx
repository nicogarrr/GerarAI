import { readFileSync } from 'node:fs';
import { fireEvent, render, screen } from '@testing-library/react';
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

  it.each(['en', 'es'] as const)('declares a null aggregate as not evaluable, never as 0/100 (%s)', (locale) => {
    render(<MoatMethodPanel moat={withMethod({
      status: 'not_evaluable',
      categories_evaluated: 0,
      aggregate: {
        strength: null, comparable: false, method: 'Fixture aggregate method sentence.',
        evaluated_categories: [],
        excluded_categories: [{ type: 'network_effects', status: 'no_sourced_evidence' }],
      },
    })} ti={createTranslator(locale)} locale={locale} />);
    expect(screen.queryByText('0/100')).not.toBeInTheDocument();
    // Compacto: titular corto; la explicación larga vive tras la (i).
    expect(screen.getByText(locale === 'en' ? 'Not evaluable' : 'No evaluable')).toBeInTheDocument();
    expect(screen.queryByText(locale === 'en' ? /not enough primary-source evidence/i : /falta evidencia de fuente primaria/i)).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Más información|More information/ }));
    expect(screen.getByText(locale === 'en' ? /not enough primary-source evidence/i : /falta evidencia de fuente primaria/i)).toBeInTheDocument();
    const method = screen.getByText(/Fixture aggregate method sentence\./);
    expect(method).toBeInTheDocument();
  });

  it('omits the panel for old payloads without method fields instead of inventing them', () => {
    const ui = render(<MoatMethodPanel moat={baseMoat} ti={ti} locale="en" />);
    expect(ui.container).toBeEmptyDOMElement();
    const uiNull = render(<MoatMethodPanel moat={null} ti={ti} locale="en" />);
    expect(uiNull.container).toBeEmptyDOMElement();
  });

  it('a real aggregate of 0 (evidence against) renders as 0/100, never as not evaluable', () => {
    // Mutante: comprobar falsedad (!strength) en vez de null tumba este test
    // pintando un 0 real como "no evaluable", que es la mentira contraria.
    render(<MoatMethodPanel moat={withMethod({ aggregate: {
      strength: 0, comparable: true, method: 'Fixture method.',
      evaluated_categories: ['switching_costs'], excluded_categories: [],
    } })} ti={ti} locale="en" />);
    expect(screen.getByText('0/100')).toBeInTheDocument();
    expect(screen.queryByText(/not evaluable/i)).not.toBeInTheDocument();
  });

  it('needs BOTH score_version and aggregate: either one alone renders nothing', () => {
    const onlyVersion = render(<MoatMethodPanel moat={{ ...baseMoat, score_version: 'MOAT_EVIDENCE_V2' }} ti={ti} locale="en" />);
    expect(onlyVersion.container).toBeEmptyDOMElement();
    const onlyAggregate = render(<MoatMethodPanel moat={{ ...baseMoat, aggregate: {
      strength: 10, comparable: true, method: 'Fixture method.',
      evaluated_categories: ['switching_costs'], excluded_categories: [],
    } }} ti={ti} locale="en" />);
    expect(onlyAggregate.container).toBeEmptyDOMElement();
  });

  it('an empty excluded list paints no unevaluated block', () => {
    render(<MoatMethodPanel moat={withMethod({ aggregate: {
      strength: 70, comparable: true, method: 'Fixture method.',
      evaluated_categories: ['switching_costs', 'scale_economies'], excluded_categories: [],
    }, unevaluated_moats: [] })} ti={ti} locale="en" />);
    expect(screen.queryByText(/Considered but not scored/)).not.toBeInTheDocument();
    expect(screen.queryByRole('list')).not.toBeInTheDocument();
  });

  it('falls back to the aggregate category lists when the top-level counts are absent', () => {
    const moat = withMethod();
    delete moat.categories_total;
    delete moat.categories_evaluated;
    render(<MoatMethodPanel moat={moat} ti={ti} locale="en" />);
    expect(screen.getByText(/2 of 4/)).toBeInTheDocument();
  });

  it('labels low evidence coverage as partial next to the aggregate', () => {
    render(<MoatMethodPanel moat={withMethod()} ti={ti} locale="en" />);
    expect(screen.getByText(/20% coverage/)).toBeInTheDocument();
    expect(screen.getByText(/partial: under 90%/)).toBeInTheDocument();
  });

  it('does not label full coverage as partial', () => {
    render(<MoatMethodPanel moat={withMethod({
      categories_total: 10,
      categories_evaluated: 10,
      aggregate: {
        strength: 80, comparable: true, method: 'Fixture method.',
        evaluated_categories: ['switching_costs'], excluded_categories: [],
      },
      unevaluated_moats: [],
    })} ti={ti} locale="en" />);
    expect(screen.getByText(/100% coverage/)).toBeInTheDocument();
    expect(screen.queryByText(/partial: under 90%/)).not.toBeInTheDocument();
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

describe('moat method panel wiring in the research page', () => {
  const page = readFileSync('app/(root)/research/[ticker]/page.tsx', 'utf8');

  it('imports and renders MoatMethodPanel with the fetched moat', () => {
    expect(page).toContain('MoatMethodPanel');
    expect(page).toContain('<MoatMethodPanel moat={moat} ti={t} locale={locale} />');
  });
});
