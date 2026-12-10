import { prerender } from 'react-dom/static';
import { beforeEach, describe, expect, it, vi } from 'vitest';

// Reserva 2 de A3 sobre #6792/#6794: la marca «valor extraordinario» del
// listado ad-hoc de /screeners (app/(root)/screeners/page.tsx) no tenía
// test. El backend la emite en el criterio (metric_plausibility.py); aquí
// se fija que la fila que la trae la pinta junto al valor y la que no la
// trae no muestra nada. La página de filtro guardado tiene la suya en
// saved-screen-page-branches.test.tsx.
const mocks = vi.hoisted(() => ({
  locale: 'es',
  getScreenerWorkspace: vi.fn(),
  getScreenerMetricCoverage: vi.fn(),
  runAdHocScreen: vi.fn(),
  refresh: vi.fn(),
  replace: vi.fn(),
}));

vi.mock('next/headers', () => ({
  cookies: async () => ({ get: () => ({ value: mocks.locale }) }),
}));
vi.mock('next/navigation', () => ({
  useRouter: () => ({ refresh: mocks.refresh, replace: mocks.replace }),
  usePathname: () => '/screener', // ScreenerTabs (#7304) lee usePathname: sin el, el mock falla
}));
vi.mock('react-dom', async (original) => ({ ...(await original<typeof import('react-dom')>()), useFormStatus: () => ({ pending: false }) }));
vi.mock('@/lib/actions/research-tools.actions', () => ({
  createCustomMetricResult: vi.fn(),
  createSavedScreenResult: vi.fn(),
  updateSavedScreenResult: vi.fn(),
  deleteSavedScreen: vi.fn(),
  getScreenerMetricCoverage: mocks.getScreenerMetricCoverage,
  getScreenerWorkspace: mocks.getScreenerWorkspace,
  runAdHocScreen: mocks.runAdHocScreen,
}));

import ScreenersPage from '@/app/(root)/screeners/page';
import type { ScreenResult, ScreenResultRow } from '@/lib/screener-types';

const rowOf = (over: Partial<ScreenResultRow> = {}): ScreenResultRow => ({
  company_id: 11,
  ticker: 'AAA',
  name: 'Alpha',
  matched: true,
  rank_value: '12',
  coverage_percent: 100,
  confidence: '0.9',
  latest_data_at: '2026-11-29',
  missing_fields: [],
  criteria: [],
  ...over,
});

const resultOf = (over: Partial<ScreenResult> = {}): ScreenResult => ({
  criteria: [],
  ranking_formula: null,
  ranking_direction: 'desc',
  company_count: 2,
  match_count: 1,
  results: [],
  ...over,
});

async function renderPage(search: Record<string, string>) {
  const page = await ScreenersPage({ searchParams: Promise.resolve(search) });
  const { prelude } = await prerender(page);
  return new Response(prelude).text();
}

beforeEach(() => {
  mocks.locale = 'es';
  for (const key of ['getScreenerWorkspace', 'getScreenerMetricCoverage', 'runAdHocScreen'] as const) {
    mocks[key].mockClear();
  }
  mocks.getScreenerWorkspace.mockResolvedValue({ metrics: [], screens: [] });
  mocks.getScreenerMetricCoverage.mockResolvedValue(null);
});

describe('/screeners ad-hoc: marca «valor extraordinario»', () => {
  it('se ve junto al criterio que la trae y solo ahí', async () => {
    mocks.runAdHocScreen.mockResolvedValueOnce(resultOf({
      match_count: 2,
      results: [
        rowOf({ criteria: [{ left: 'net_margin', operator: '>', right: '0.1', passed: true, left_value: '3.951', extraordinary: true }] }),
        rowOf({ company_id: 12, ticker: 'BBB', name: 'Beta', criteria: [{ left: 'net_margin', operator: '>', right: '0.1', passed: true, left_value: '0.4' }] }),
      ],
    }));
    const html = await renderPage({ left: 'net_margin', operator: '>', right: '0.1' });
    expect(html).toContain('AAA');
    expect(html).toContain('BBB');
    expect(html.match(/valor extraordinario/g)).toHaveLength(1);
  });

  it('sin criterio marcado el texto no aparece', async () => {
    mocks.runAdHocScreen.mockResolvedValueOnce(resultOf({
      match_count: 1,
      results: [rowOf({ criteria: [{ left: 'net_margin', operator: '>', right: '0.1', passed: true, left_value: '0.4' }] })],
    }));
    const html = await renderPage({ left: 'net_margin', operator: '>', right: '0.1' });
    expect(html).toContain('AAA');
    expect(html).not.toContain('valor extraordinario');
  });
});
