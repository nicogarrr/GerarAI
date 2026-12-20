import { fireEvent, render, screen } from '@testing-library/react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it, vi } from 'vitest';
import { createTranslator } from '@/lib/i18n/translate';
import { expectationMetricLabel, reviewStatusLabel } from '@/lib/research/expectation-labels';
import { modelConditionState } from '@/lib/research/coverage-state';
import { describeFairValue, describeTrade } from '@/lib/research/journal-trade';

vi.mock('@/lib/actions/research.actions', () => ({
    createResearchDecision: vi.fn(),
    linkResearchDecisionTrade: vi.fn(),
    recordResearchDecisionOutcome: vi.fn(),
    reviewResearchExpectations: vi.fn(),
}));

const en = createTranslator('en');

describe('diario y expectativas en inglés', () => {
    it('operación y valor justo con formato inglés', () => {
        const trade = { id: 1, trade_date: '2026-03-12', action: 'buy', action_label: 'Compra', quantity: 10, price: 70.5, currency: 'USD' };
        expect(describeTrade(trade, en, 'en')).toBe('Buy 10 @ 70.50 USD · 2026-03-12');
        expect(describeTrade(trade)).toBe('Compra 10 @ 70,50 USD · 12/03/2026');
        expect(describeFairValue(null, en, 'en')).toBe('Fair value that day: no valuation before the trade.');
        const reading = { value: 90, source: 'tesis' as const, version: 1, as_of: '2026-01-10', stale: false, label: 'Thesis v1', margin_vs_trade_price: 0.25, note: null };
        expect(describeFairValue(reading, en, 'en')).toBe('Fair value that day: 90.00 (Thesis v1, 2026-01-10) · margin +25.0%');
    });

    it('estados, métricas y condiciones', () => {
        expect(reviewStatusLabel('pending_actual', en)).toBe('waiting for results');
        expect(reviewStatusLabel('nuevo', en)).toBe('nuevo');
        expect(expectationMetricLabel('fcf_per_share', en)).toBe('FCF per share');
        expect(expectationMetricLabel('metrica_nueva', en)).toBe('metrica nueva');
        expect(modelConditionState({ id: 'roic_above_wacc', value: 0.1, comparison: null, status: 'ok' }, true, en)).toBe('Pending: no WACC data');
        expect(modelConditionState({ id: 'roic_above_wacc', value: 0.1, comparison: null, status: 'ok' }, true)).toBe('Pendiente: WACC sin datos');
    });

    it('el panel del diario se pinta en inglés', async () => {
        const { DecisionAndRealityPanel, journalVersionLabel } = await import('@/components/research/FundamentalModelPanels');
        expect(journalVersionLabel({ thesis_version_id: 7, model_version_id: null, metadata: { thesis_version: 3 } }, en)).toBe('Against thesis v3 · no model');
        const html = renderToStaticMarkup(<DecisionAndRealityPanel ticker="AAPL" decisions={[]} reviews={[]} t={en} locale="en" />);
        expect(html).toContain('Decision journal');
        expect(html).toContain('Record decision');
        expect(html).toContain('Expectations vs reality');
        expect(html).not.toContain('Diario de decisiones');
    });
});

it('only folds the journal form when no decisions have been recorded', async () => {
    const { DecisionAndRealityPanel } = await import('@/components/research/FundamentalModelPanels');
    const empty = renderToStaticMarkup(<DecisionAndRealityPanel ticker="AAPL" decisions={[]} reviews={[]} t={en} locale="en" />);
    expect(empty).toMatch(/<details class="[^"]+"><summary/);
    expect(empty).toMatch(/<details[^>]*>.*name="rationale".*<\/details>/);
    const entry = {
        id: 1, decision: 'hold', decision_date: '2026-11-03', rationale: 'Fixture rationale',
        thesis_version_id: 7, model_version_id: 9, metadata: {}, what_must_be_true: [], price: null, status: 'open', transaction: null, fair_value_on_day: null,
    } as Parameters<typeof DecisionAndRealityPanel>[0]['decisions'][number];
    const populated = renderToStaticMarkup(<DecisionAndRealityPanel ticker="AAPL" decisions={[entry]} reviews={[]} t={en} locale="en" />);
    expect(populated).toContain('<details open');
    expect(populated).toContain('Fixture rationale');
});

it('la memoria de la decisión devuelve condiciones, estado y precio al registrar', async () => {
    const { DecisionAndRealityPanel } = await import('@/components/research/FundamentalModelPanels');
    const entry = {
        id: 2, decision: 'buy', decision_date: '2026-11-03', rationale: 'Fixture rationale',
        thesis_version_id: 7, model_version_id: 9, metadata: { thesis_version: 3 },
        what_must_be_true: ['Revenue grows double digits', '  ', 'ROIC stays above WACC'],
        price: 123.456, status: 'open', transaction: null, fair_value_on_day: null,
    } as Parameters<typeof DecisionAndRealityPanel>[0]['decisions'][number];
    const html = renderToStaticMarkup(<DecisionAndRealityPanel ticker="AAPL" decisions={[entry]} reviews={[]} t={en} locale="en" />);
    expect(html).toContain('What must be true');
    expect(html).toContain('Revenue grows double digits');
    expect(html).toContain('ROIC stays above WACC');
    expect(html).toContain('not reviewed yet');
    expect(html).toContain('price when recorded 123.46');
    const many = Array.from({ length: 10 }, (_, i) => ({ ...entry, id: i + 1, what_must_be_true: [] }));
    const truncated = renderToStaticMarkup(<DecisionAndRealityPanel ticker="AAPL" decisions={many} reviews={[]} t={en} locale="en" />);
    expect(truncated).toContain('and 2 more');
});

it('only links a filing if selected, and shows its own historical thesis and original source', async () => {
    const { DecisionAndRealityPanel } = await import('@/components/research/FundamentalModelPanels');
    const source = 'https://www.sec.gov/Archives/edgar/data/9999999999/00099999999926000001/results.htm';
    const entry = {
        id: 3, decision: 'hold', decision_date: '2026-11-04', rationale: 'Fixture rationale',
        thesis_version_id: 7, model_version_id: null,
        metadata: { thesis_version: 2, filing_evidence: { thesis_version: 1, source_url: source } },
        what_must_be_true: [], price: null, status: 'open', transaction: null, fair_value_on_day: null,
    } as Parameters<typeof DecisionAndRealityPanel>[0]['decisions'][number];
    const filing = {
        id: 42, alert_type: 'thesis_invalidation_filing', source_url: source, severity: 'high',
        metadata: {
            source: { document_id: 100, published_at: '2026-11-03T18:00:00Z' }, document_id: 100, thesis_version_id: 6,
            thesis_rule: { status: 'crossed', metric: 'roic', operator: '<', threshold: 0.08 },
        },
    } as unknown as NonNullable<Parameters<typeof DecisionAndRealityPanel>[0]['alerts']>[number];
    const other = { ...filing, id: 43, alert_type: 'earnings_release' };
    const sameTitleSameDay = {
        ...filing, id: 44, source_url: 'https://www.sec.gov/Archives/edgar/data/9999999999/00099999999926000002/results.htm',
        metadata: { ...filing.metadata, document_id: 101, source: { document_id: 101, published_at: '2026-11-03T18:00:00Z' } },
    };
    const html = renderToStaticMarkup(<DecisionAndRealityPanel ticker="TSTUS" decisions={[entry]} reviews={[]} alerts={[filing, other, sameTitleSameDay]} t={en} locale="en" />);
    expect(html).toContain('Linked earnings alert (optional)');
    expect(html).toContain('<option value="" selected="">No linked alert</option>');
    expect(html).toContain('<option value="42">');
    expect(html).not.toContain('<option value="43">');
    const choices = [...html.matchAll(/<option value="(?:42|44)">([^<]+)<\/option>/g)].map((match) => match[1]);
    expect(choices).toHaveLength(2);
    expect(new Set(choices).size).toBe(2);
    expect(html).toContain('Against thesis v2');
    expect(html).toContain('Filing assessed against thesis v1.');
    expect(html).toContain(`href="${source}"`);
});

it('previews the exact selected source before recording and clears it on form reset in Spanish', async () => {
    const { JournalFilingSelect } = await import('@/components/research/JournalFilingSelect');
    const es = createTranslator('es');
    const urlA = 'https://www.sec.gov/Archives/edgar/data/9999999999/00099999999926000001/results.htm';
    const urlB = urlA.replace('26000001', '26000002');
    const sourceLabel = es('research.changesFeed.openExactSource');
    const label = es('research.journal.filingAlert');
    render(<form aria-label="Prueba"><JournalFilingSelect options={[
        { id: 42, label: 'Doc. 100 · results.htm · ROIC < 0,08', url: urlA },
        { id: 44, label: 'Doc. 101 · results.htm · ROIC < 0,08', url: urlB },
    ]} label={label} noneLabel={es('research.journal.noFilingAlert')} sourceLabel={sourceLabel} selectClass="" /></form>);
    const select = screen.getByRole('combobox', { name: label }) as HTMLSelectElement;
    expect(select.value).toBe('');
    expect(screen.queryByRole('link', { name: new RegExp(sourceLabel) })).toBeNull();
    fireEvent.change(select, { target: { value: '42' } });
    expect(screen.getByRole('link', { name: new RegExp(sourceLabel) }).getAttribute('href')).toBe(urlA);
    fireEvent.change(select, { target: { value: '44' } });
    const preview = screen.getByRole('link', { name: new RegExp(sourceLabel) });
    expect(preview.getAttribute('href')).toBe(urlB);
    expect(preview.textContent).toContain(urlB);
    fireEvent.reset(screen.getByRole('form', { name: 'Prueba' }));
    expect(select.value).toBe('');
    expect(screen.queryByRole('link', { name: new RegExp(sourceLabel) })).toBeNull();
});
