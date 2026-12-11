import { prerender } from 'react-dom/static';
import { beforeEach, describe, expect, it, vi } from 'vitest';

// Guardar filtro y catálogo canónico: se renderiza la página real.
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
import { SCREENER_PRESETS, screenerPresetHref } from '@/lib/screener-presets';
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


const dom = (html: string) => new DOMParser().parseFromString(html, 'text/html');
const hidden = (form: Element) => Object.fromEntries([...form.querySelectorAll('input[type=hidden]')].map((i) => [(i as HTMLInputElement).name, (i as HTMLInputElement).value]));
const saveForms = (doc: Document) => [...doc.querySelectorAll('form')].filter((f) => f.getAttribute('aria-label') === 'Guardar este filtro');

beforeEach(() => {
  mocks.locale = 'es';
  for (const key of ['getScreenerWorkspace', 'getScreenerMetricCoverage', 'runAdHocScreen'] as const) mocks[key].mockClear();
  mocks.getScreenerWorkspace.mockResolvedValue({ metrics: [], screens: [] });
  mocks.getScreenerMetricCoverage.mockResolvedValue(null);
});

describe('/screeners: «Guardar este filtro»', () => {
  it('(a) desde un resultado de 1 criterio guarda left/operator/right/ranking de ESE criterio', async () => {
    mocks.runAdHocScreen.mockResolvedValueOnce(resultOf({
      criteria: [{ left: 'gross_margin', operator: '<', right: '0.33' }],
      ranking_formula: 'roic', ranking_direction: 'asc',
      results: [rowOf()],
    }));
    const doc = dom(await renderPage({ left: 'gross_margin', operator: '<', right: '0.33' }));
    const results = [...doc.querySelectorAll('section')].find((s) => s.textContent?.includes('Resultados del filtro'))!;
    const forms = saveForms(doc).filter((f) => results.contains(f));
    expect(forms).toHaveLength(1);
    expect(hidden(forms[0])).toEqual({ name: expect.stringMatching(/^Margen bruto < 33,00\s%$/), left: 'gross_margin', operator: '<', right: '0.33', ranking_formula: 'roic', ranking_direction: 'asc' });
    const button = forms[0].querySelector('button')!;
    expect(button.textContent).toContain('Guardar este filtro');
    expect(button.className).toMatch(/(^|\s)min-h-11(\s|$)/);
    expect(button.className).not.toContain('rounded-full');
  });

  it('(a) con 0 o 2 criterios en el resultado no ofrece guardar', async () => {
    for (const criteria of [[], [{ left: 'roic', operator: '>', right: '0.1' }, { left: 'roe', operator: '>', right: '0.1' }]]) {
      mocks.runAdHocScreen.mockResolvedValueOnce(resultOf({ criteria: criteria as ScreenResult['criteria'], results: [rowOf()] }));
      const doc = dom(await renderPage({ left: 'roic', operator: '>', right: '0.1' }));
      const results = [...doc.querySelectorAll('section')].find((s) => s.textContent?.includes('Resultados del filtro'))!;
      expect(saveForms(doc).filter((f) => results.contains(f))).toHaveLength(0);
    }
  });

  it('(b)(d)(e) los presets solo enlazan a su filtro: un único «Guardar este filtro» junto a los resultados', async () => {
    mocks.runAdHocScreen.mockResolvedValueOnce(resultOf({
      criteria: [{ left: 'roic', operator: '>=', right: '0.15' }],
      results: [rowOf()],
    }));
    const doc = dom(await renderPage({ left: 'roic', operator: '>=', right: '0.15' }));
    const forms = saveForms(doc);
    expect(forms).toHaveLength(1);
    const results = [...doc.querySelectorAll('section')].find((s) => s.textContent?.includes('Resultados del filtro'))!;
    expect(results.contains(forms[0])).toBe(true);
    const presetSection = doc.querySelector('section[aria-labelledby="screener-presets-title"]')!;
    expect(presetSection.querySelectorAll('form')).toHaveLength(0);
    const hrefs = [...presetSection.querySelectorAll('a')].map((a) => a.getAttribute('href'));
    expect(hrefs).toHaveLength(SCREENER_PRESETS.length);
    SCREENER_PRESETS.forEach((preset, i) => {
      expect(hrefs[i]).toBe(screenerPresetHref(preset));
    });
    expect(new Set(hrefs).size).toBe(SCREENER_PRESETS.length);
    // Auditoría 8, hallazgo 8: al ejecutar el filtro la pestaña activa se
    // queda en «Explorar», no salta a «Mis filtros».
    const tabs = [...doc.querySelectorAll('nav[aria-label="Secciones del screener"] a')];
    const activeTab = tabs.find((a) => a.getAttribute('aria-current') === 'page');
    expect(activeTab?.textContent).toBe('Explorar');
  });

  it('(b) sin resultados no hay ningún «Guardar este filtro» en la página', async () => {
    const doc = dom(await renderPage({}));
    expect(saveForms(doc)).toHaveLength(0);
  });

  it('(c) el catálogo no aparece con cobertura null, [] ni sin coincidencias', async () => {
    for (const coverage of [null, [], ['otra_metrica']]) {
      mocks.getScreenerMetricCoverage.mockResolvedValueOnce(coverage);
      const html = await renderPage({});
      expect(html).not.toContain('screener-catalog-title');
      expect(html).not.toContain('Catálogo canónico');
    }
  });

  it('(c) con cobertura parcial muestra solo esas métricas, en orden del catálogo y sin ejecutar', async () => {
    mocks.getScreenerMetricCoverage.mockResolvedValueOnce(['revenue', 'roic', 'no_catalogo']);
    const doc = dom(await renderPage({}));
    const section = doc.querySelector('section[aria-labelledby="screener-catalog-title"]')!;
    expect(section.querySelector('h2')!.textContent).toBe('Catálogo canónico: 2 métricas con datos');
    const hrefs = [...section.querySelectorAll('a')].map((a) => a.getAttribute('href'));
    expect(hrefs).toEqual(['/screeners?left=roic&operator=%3E%3D', '/screeners?left=revenue&operator=%3E%3D']);
  });
});
