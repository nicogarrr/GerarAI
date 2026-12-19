import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { CompanyEventsPanel } from '@/components/research/CompanyEventsPanel';
import type { CompanyEventsHub } from '@/lib/research/company-events';

const entry = { period: '2026-09-30', quarter: 3, year: 2026,
  eps_actual: null, eps_estimate: null, eps_surprise_percent: null,
  revenue_actual: null, revenue_estimate: null, source: 'Finnhub /stock/earnings' };
const data: CompanyEventsHub = {
  events: { ticker: 'AAPL', as_of: '2026-12-19', calendar_status: 'ok', eps_history_status: 'ok',
    next_event: null, source: 'Finnhub', note: null, history: [
      { ...entry, period: '2026-10-28', release_date: '2026-10-28' },
      { ...entry, fiscal_period: '2026-09-30' },
      { ...entry, period: '2026-05-01', quarter: 2 },
      { ...entry, period: '2026-11-01', release_date: '2026-11-01', fiscal_period: '2026-10-31' },
    ] },
  filings: null, materials: null, splits: null,
};
describe('company results date semantics', () => {
  it.each([
    ['es', 'Fecha de publicación', 'Cierre fiscal', 'Fecha sin clasificar'],
    ['en', 'Release date', 'Fiscal period end', 'Unclassified date'],
  ] as const)('labels independent dates in %s', (locale, release, fiscal, unknown) => {
    const html = renderToStaticMarkup(<CompanyEventsPanel data={data} locale={locale} />);
    expect(html).toContain(`${release}: 2026-10-28`);
    expect(html).toContain(`${fiscal}: 2026-09-30`);
    expect(html).toContain(`${unknown}: 2026-05-01`);
    expect(html).toContain(`${release}: 2026-11-01 · ${fiscal}: 2026-10-31`);
  });
});
