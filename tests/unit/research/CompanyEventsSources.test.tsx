import { render, screen } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { CompanyEventsSources } from '@/components/research/CompanyEventsSources';
import type { CompanyEventsHub } from '@/lib/research/company-events';

const hub: CompanyEventsHub = {
  events: { ticker: 'BN', as_of: '2026-12-07', calendar_status: 'ok', eps_history_status: 'ok', next_event: null, history: [], source: 'Finnhub', note: null },
  filings: { ticker: 'BN', as_of: '2026-12-07', sec_status: 'ok', filings: [], source: 'SEC', note: null },
  materials: { ticker: 'BN', as_of: '2026-12-07', status: 'ok', items: [], source: 'SEC' },
  splits: null,
};
beforeEach(() => { vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener() {}, removeEventListener() {} })); });
const empty = /No verified events in the calendar/;
const props = { ticker: 'BN', today: '2026-12-07', locale: 'en' } as const;

it('preserves provider-specific states beside issuer results when upstream says ok without rows', () => {
  render(<CompanyEventsSources {...props} hub={hub} />);
  expect(screen.queryByText(empty)).not.toBeInTheDocument();
  expect(screen.getByText(/The next date could not be verified/)).toBeInTheDocument();
  expect(screen.getByText(/A proxy or vote results could not be verified/)).toBeInTheDocument();
  expect(screen.getByText(/Earnings history could not be verified/)).toBeInTheDocument();
  expect(screen.getByText(/No 8-K.*could be verified/)).toBeInTheDocument();
  expect(screen.getByText(/A results 8-K.*could not be verified/)).toBeInTheDocument();
  expect(screen.queryByText(/index read|No results history in the source/)).not.toBeInTheDocument();
  expect(screen.getByTestId('latest-ir-results')).toBeInTheDocument();
});

it.each<CompanyEventsHub>([
  { ...hub, events: { ...hub.events!, calendar_status: 'partial' } },
  { ...hub, events: { ...hub.events!, eps_history_status: 'unavailable' } },
  { ...hub, filings: { ...hub.filings!, sec_status: 'unavailable' } },
  { ...hub, materials: { ...hub.materials!, status: 'no_disponible' } },
  { ...hub, filings: null },
])('never calls degraded backend reads a clean empty response (%o)', (value) => {
  render(<CompanyEventsSources {...props} hub={value} />);
  expect(screen.queryByText(empty)).not.toBeInTheDocument();
  expect(screen.getByTestId('latest-ir-results')).toBeInTheDocument();
});
