import { act, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

import CompareView from '@/components/search/CompareView';
import { LocaleProvider } from '@/lib/i18n/client';
import { fairValueReading, humanFairValueReason, valuationBreakdown } from '@/lib/watchlist/list-overview';
import { watchlistSummaryQuotes } from '@/lib/watchlist/summary-quotes';

const prices = vi.hoisted(() => vi.fn());
vi.mock('@/lib/market/extended-quotes-fetch', () => ({ fetchExtendedQuotes: prices }));
vi.mock('@/components/share/SavedViewsBar', () => ({ default: () => null }));

const quote = { price: 100, currency: 'USD' };
const monitor = {
  fair_value: null, fair_value_publishable: false, fair_value_source: null,
  fair_value_label: 'Sin valor justo', fair_value_reason: 'insufficient_data',
  currency: 'USD', valuation_side: null,
};
const missing = { ...quote, value: null, publishable: false, reason: 'insufficient_data' };
const example = { ...quote, value: 987, publishable: false };
const regular = { ...quote, value: 114, publishable: true };

beforeEach(() => {
  prices.mockReset();
  prices.mockResolvedValue({ ACME: quote, DEMO: quote });
});
afterEach(() => {
  vi.unstubAllGlobals();
  localStorage.clear();
  window.history.replaceState(null, '', '/');
});

function compare(a: object, b: object, locale: 'en' | 'es' = 'en') {
  vi.stubGlobal('fetch', vi.fn(async () => ({
    ok: true, json: async () => ({ data: { ACME: { fair_value: a }, DEMO: { fair_value: b } } }),
  })));
  render(<LocaleProvider locale={locale}><CompareView initialSymbols={['ACME', 'DEMO']} /></LocaleProvider>);
}

function fairCells() {
  return within(screen.getByRole('rowheader', { name: 'Fair value' }).closest('tr')!).getAllByRole('cell');
}

it('does not flash a non-publishable extreme while the quote is still in flight', async () => {
  const wait = Promise.withResolvers<Record<string, typeof quote>>();
  prices.mockReturnValueOnce(wait.promise);
  compare(example, regular);
  await screen.findByText(/114/);
  expect(fairCells()[0]).not.toHaveTextContent('987');
  await act(async () => wait.resolve({ ACME: quote, DEMO: quote }));
  expect(fairCells()[0]).toHaveTextContent(/Valuation quarantined/);
  expect(fairCells()[0]).not.toHaveTextContent('987');
  expect(fairCells()[1]).toHaveTextContent('114');
});

it('does not publish uncheckable estimates when prices fail, but keeps independent results', async () => {
  prices.mockRejectedValueOnce(new Error('offline'));
  compare(example, regular);
  await screen.findByText(/114/);
  expect(fairCells()[0]).not.toHaveTextContent('987');
  expect(fairCells()[0]).toHaveTextContent(/comparable price/i);
  expect(fairCells()[1]).toHaveTextContent('114');
});

it('does not turn a missing or invalid valuation into a code or a zero price', async () => {
  compare(missing, { ...regular, value: 0 });
  await screen.findByText(/insufficient data for valuation/);
  const [a, b] = fairCells();
  expect(a).not.toHaveTextContent('insufficient_data');
  expect(b).toHaveTextContent('No data');
});

it('labels a reviewed extreme, not an ordinary publishable figure', async () => {
  compare({ ...example, publishable: true }, { ...regular, publishable: false });
  await screen.findByText('Fair value not publishable yet');
  expect(fairCells()[0]).toHaveTextContent(/>5×.*outside the 0\.2x–5x band/i);
  expect(fairCells()[0]).not.toHaveTextContent('987');
  expect(fairCells()[1]).toHaveTextContent('114');
});

it('keeps Spanish in the ES view and never displays the backend code', async () => {
  compare(missing, regular, 'es');
  expect(await screen.findByText('faltan datos para valorar')).toBeInTheDocument();
  expect(screen.queryByText('insufficient_data')).not.toBeInTheDocument();
});

it('uses the same explanation for the watchlist header, row and card', () => {
  const row = fairValueReading(monitor, 100, 'USD', 'en');
  const { unratedReasons } = valuationBreakdown([monitor, monitor], 'en');
  const [card] = watchlistSummaryQuotes([{ symbol: 'ACME', ...quote }], { items: { ACME: monitor } }, null, 'en');
  expect(row.reason).toBe('insufficient data for valuation');
  expect(row.label).toBe('No fair value');
  expect(unratedReasons).toEqual([{ reason: row.reason, count: 2 }]);
  expect(card.fairValue.reason).toBe(row.reason);
  expect(card.fairValue.label).toBe(row.label);
  expect(humanFairValueReason('constructor', 'en')).toBe('valuation unavailable');
  expect(humanFairValueReason('new_code_2', 'en')).toBe('valuation unavailable');
  expect(humanFairValueReason('No comparable period.', 'en')).toBe('No comparable period.');
});
