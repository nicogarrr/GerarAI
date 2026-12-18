import { prerender } from 'react-dom/static';
import { beforeEach, describe, expect, it, vi } from 'vitest';

// Guardar filtro y catálogo canónico: se renderiza la página real.
const mocks = vi.hoisted(() => ({
  locale: 'es',
  getScreenerMetrics: vi.fn(),
  getScreenerMetricCoverage: vi.fn(),
  runAdHocScreen: vi.fn(),
  refresh: vi.fn(),
  replace: vi.fn(),
  redirect: vi.fn(),
}));

vi.mock('next/headers', () => ({
  cookies: async () => ({ get: () => ({ value: mocks.locale }) }),
  headers: async () => new Headers(),
}));
vi.mock('next/navigation', () => ({
  useRouter: () => ({ refresh: mocks.refresh, replace: mocks.replace }),
  redirect: mocks.redirect,
  usePathname: () => '/screener', // ScreenerTabs (#7304) lee usePathname: sin el, el mock falla
}));
vi.mock('react-dom', async (original) => ({ ...(await original<typeof import('react-dom')>()), useFormStatus: () => ({ pending: false }) }));
vi.mock('@/lib/actions/research-tools.actions', () => ({
  createCustomMetricResult: vi.fn(),
  createSavedScreenResult: vi.fn(),
  updateSavedScreenResult: vi.fn(),
  deleteSavedScreen: vi.fn(),
  getScreenerMetricCoverage: mocks.getScreenerMetricCoverage,
  getScreenerMetrics: mocks.getScreenerMetrics,
  getSavedScreens: vi.fn(async () => []),
  runAdHocScreen: mocks.runAdHocScreen,
}));

import * as LegacyScreenersRoute from '@/app/(root)/screeners/page';
import { ScreenersWorkspace as ScreenersPage } from '@/components/screeners/ScreenersWorkspace';
import { SCREENER_PRESETS, screenerPresetHref } from '@/lib/screener-presets';
import type { ScreenResult, ScreenResultRow } from '@/lib/screener-types';
import { AppError } from '@/lib/types/errors';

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

async function renderPage(search: Record<string, string | string[]>) {
  const page = await ScreenersPage({ searchParams: Promise.resolve(search) });
  const { prelude } = await prerender(page);
  return new Response(prelude).text();
}


const dom = (html: string) => new DOMParser().parseFromString(html, 'text/html');
const saveButtons = (doc: Document) => [...doc.querySelectorAll('button')].filter((b) => b.textContent?.trim() === 'Guardar este filtro');
const saveForms = (doc: Document) => [...doc.querySelectorAll('form')].filter((f) => f.getAttribute('aria-label') === 'Guardar este filtro');

beforeEach(() => {
  mocks.locale = 'es';
  for (const key of ['getScreenerMetrics', 'getScreenerMetricCoverage', 'runAdHocScreen'] as const) mocks[key].mockReset();
  mocks.getScreenerMetrics.mockResolvedValue([]);
  mocks.getScreenerMetricCoverage.mockResolvedValue(null);
});

describe('/screener?tab=filtros: «Guardar este filtro»', () => {
  it('(a) desde un resultado de 1 criterio ofrece confirmar antes de crear el formulario', async () => {
    mocks.runAdHocScreen.mockResolvedValueOnce(resultOf({
      criteria: [{ left: 'gross_margin', operator: '<', right: '0.33' }],
      ranking_formula: 'roic', ranking_direction: 'asc',
      results: [rowOf()],
    }));
    const doc = dom(await renderPage({ left: 'gross_margin', operator: '<', right: '0.33' }));
    const results = [...doc.querySelectorAll('section')].find((s) => s.textContent?.includes('Resultados del filtro'))!;
    const buttons = saveButtons(doc).filter((b) => results.contains(b));
    expect(buttons).toHaveLength(1);
    expect(saveForms(doc)).toHaveLength(0);
    const [button] = buttons;
    expect(button.type).toBe('button');
    expect(button.className).toMatch(/(^|\s)min-h-11(\s|$)/);
    expect(button.className).not.toContain('rounded-full');
  });

  it('(a) con 0 o 2 criterios en el resultado no ofrece guardar', async () => {
    for (const criteria of [[], [{ left: 'roic', operator: '>', right: '0.1' }, { left: 'roe', operator: '>', right: '0.1' }]]) {
      mocks.runAdHocScreen.mockResolvedValueOnce(resultOf({ criteria: criteria as ScreenResult['criteria'], results: [rowOf()] }));
      const doc = dom(await renderPage({ left: 'roic', operator: '>', right: '0.1' }));
      const results = [...doc.querySelectorAll('section')].find((s) => s.textContent?.includes('Resultados del filtro'))!;
      expect(saveButtons(doc).filter((b) => results.contains(b))).toHaveLength(0);
    }
  });

  it('(b)(d)(e) los presets solo enlazan a su filtro: un único «Guardar este filtro» junto a los resultados', async () => {
    mocks.runAdHocScreen.mockResolvedValueOnce(resultOf({
      criteria: [{ left: 'roic', operator: '>=', right: '0.15' }],
      results: [rowOf()],
    }));
    const doc = dom(await renderPage({ left: 'roic', operator: '>=', right: '0.15' }));
    const buttons = saveButtons(doc);
    expect(buttons).toHaveLength(1);
    expect(saveForms(doc)).toHaveLength(0);
    const results = [...doc.querySelectorAll('section')].find((s) => s.textContent?.includes('Resultados del filtro'))!;
    expect(results.contains(buttons[0])).toBe(true);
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
    expect(saveButtons(doc)).toHaveLength(0);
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
    expect(hrefs).toEqual(['/screener?tab=filtros&left=roic&operator=%3E%3D', '/screener?tab=filtros&left=revenue&operator=%3E%3D']);
  });
});


describe('/screeners: ejecución y desconexión', () => {
  const query = { left: 'roic', operator: '>=', right: '0.15', ranking: 'roe', direction: 'asc', pagina: '2' };
  const retry = '/screener?tab=filtros&left=roic&operator=%3E%3D&right=0.15&ranking=roe&direction=asc&pagina=2';
  const offline = () => new AppError('Backend offline', 'RESEARCH_API_ERROR', 503);
  const notices = (doc: Document) => [...doc.querySelectorAll('h1')].filter((h) => h.textContent?.includes('no está disponible'));
  const retries = (doc: Document) => [...doc.querySelectorAll('a')].filter((a) => a.textContent?.includes('Reintentar'));

  it('un 503 del constructor no descarta las coincidencias de una ejecución aún en curso', async () => {
    mocks.getScreenerMetrics.mockRejectedValueOnce(offline());
    const execution = Promise.withResolvers<ScreenResult>();
    mocks.runAdHocScreen.mockReturnValueOnce(execution.promise);
    const page = await ScreenersPage({ searchParams: Promise.resolve(query) });
    const rendering = prerender(page);
    // El GET ya rechazó mientras el POST sigue pendiente; no se simula una red real.
    await Promise.resolve();
    execution.resolve(resultOf({ company_count: 1, results: [rowOf()] }));
    const { prelude } = await rendering;
    const doc = dom(await new Response(prelude).text());
    expect(doc.querySelector('a[href="/research/AAA"]')).not.toBeNull();
    expect(doc.querySelectorAll('main')).toHaveLength(1);
    const outages = doc.querySelectorAll('[data-backend-offline="true"]');
    expect(outages).toHaveLength(1);
    expect(outages[0].textContent).toContain('Constructor de filtros');
    expect(outages[0].querySelector('a')?.getAttribute('href')).toBe(retry);
    expect(mocks.getScreenerMetrics).toHaveBeenCalledTimes(1);
    expect(mocks.runAdHocScreen).toHaveBeenCalledTimes(1);
  });

  it('un 503 del POST sí marca fallida la ejecución aunque el constructor cargue', async () => {
    mocks.runAdHocScreen.mockRejectedValueOnce(offline());
    const doc = dom(await renderPage(query));
    const outages = doc.querySelectorAll('[data-backend-offline="true"]');
    expect(outages).toHaveLength(1);
    expect(outages[0].textContent).toContain('Ejecución del filtro');
    expect(outages[0].querySelector('a')?.getAttribute('href')).toBe(retry);
    expect(doc.querySelector('a[href="/research/AAA"]')).toBeNull();
    expect(mocks.runAdHocScreen).toHaveBeenCalledTimes(1);
  });

  it('una caída de la ejecución conserva una única acción de reintento si el workspace también cae', async () => {
    mocks.getScreenerMetrics.mockImplementationOnce(() => Promise.resolve().then(() => { throw offline(); }));
    mocks.runAdHocScreen.mockRejectedValueOnce(offline());
    const doc = dom(await renderPage(query));
    expect(notices(doc)).toHaveLength(1);
    expect(retries(doc).map((a) => a.getAttribute('href'))).toEqual([retry]);
  });

  it('un error del filtro que llega primero no oculta después la caída del workspace', async () => {
    mocks.getScreenerMetrics.mockImplementationOnce(async () => {
      for (let i = 0; i < 5; i++) await Promise.resolve();
      throw offline();
    });
    mocks.runAdHocScreen.mockRejectedValueOnce(new AppError('Fórmula no válida', 'VALIDATION_ERROR', 400));
    const doc = dom(await renderPage(query));
    expect(doc.querySelector('[role="alert"]')).not.toBeNull();
    expect(notices(doc)).toHaveLength(1);
    expect(retries(doc).map((a) => a.getAttribute('href'))).toEqual([retry]);
  });

  it('no convierte un 403 del workspace en un error del filtro ni en desconexión', async () => {
    const forbidden = new AppError('Sin permiso para el workspace', 'RESEARCH_API_ERROR', 403);
    mocks.getScreenerMetrics.mockRejectedValueOnce(forbidden);
    mocks.runAdHocScreen.mockResolvedValueOnce(resultOf({ results: [rowOf()] }));
    const doc = dom(await renderPage(query));
    expect(doc.querySelector('a[href="/research/AAA"]')).not.toBeNull();
    expect(doc.querySelector('[role="alert"]')?.textContent).toContain('No se pudo cargar el constructor');
    expect(notices(doc)).toHaveLength(0);
    expect(mocks.runAdHocScreen).toHaveBeenCalledTimes(1);
  });

  it('un 403 del workspace llega antes que el resultado y no se presenta como caída del backend', async () => {
    const forbidden = new AppError('Sin permiso para el workspace', 'RESEARCH_API_ERROR', 403);
    let finishWorkspace!: (error: unknown) => void;
    const workspace = new Promise<never>((_, reject) => { finishWorkspace = reject; });
    let finishExecution!: (result: ScreenResult) => void;
    const execution = new Promise<ScreenResult>((resolve) => { finishExecution = resolve; });
    mocks.getScreenerMetrics.mockReturnValueOnce(workspace);
    mocks.runAdHocScreen.mockReturnValueOnce(execution);
    const page = await ScreenersPage({ searchParams: Promise.resolve(query) });
    const rendering = prerender(page);
    finishWorkspace(forbidden);
    await Promise.resolve();
    finishExecution(resultOf({ results: [rowOf()] }));
    const { prelude } = await rendering;
    const doc = dom(await new Response(prelude).text());
    expect(doc.querySelector('a[href="/research/AAA"]')).not.toBeNull();
    expect(doc.querySelector('[role="alert"]')?.textContent).toContain('No se pudo cargar el constructor');
    expect(notices(doc)).toHaveLength(0);
    expect(retries(doc)).toHaveLength(0);
  });

  it('sin ejecutar muestra la caída del workspace sin iniciar una ejecución', async () => {
    mocks.getScreenerMetrics.mockRejectedValueOnce(offline());
    const doc = dom(await renderPage({}));
    expect(notices(doc)).toHaveLength(1);
    expect(retries(doc).map((a) => a.getAttribute('href'))).toEqual(['/screener?tab=filtros']);
    expect(mocks.runAdHocScreen).not.toHaveBeenCalled();
  });
});


it('the legacy route exports only Next page members and preserves recognized query parameters', async () => {
  expect(Object.keys(LegacyScreenersRoute).sort()).toEqual(['default', 'dynamic', 'generateMetadata', 'revalidate']);
  await LegacyScreenersRoute.default({ searchParams: Promise.resolve({ left: 'roe', operator: '>=', right: '15', pagina: '2' }) });
  expect(mocks.redirect).toHaveBeenCalledWith('/screener?tab=filtros&left=roe&operator=%3E%3D&right=15&pagina=2');
});


it('prefills catalog metric without posting, then runs a complete single-click preset once', async () => {
  const prefilled = dom(await renderPage({ left: 'roic', operator: '>=' }));
  expect(prefilled.querySelector('[role="alert"]')).toBeNull();
  expect(prefilled.querySelector('[name="left"]')?.getAttribute('value')).toBe('roic');
  expect(mocks.runAdHocScreen).not.toHaveBeenCalled();
  mocks.runAdHocScreen.mockResolvedValueOnce(resultOf());
  await renderPage({ left: 'roic', operator: '>=', right: '0.15' });
  expect(mocks.runAdHocScreen).toHaveBeenCalledExactlyOnceWith({ left: 'roic', operator: '>=', right: '0.15', rankingFormula: undefined, rankingDirection: 'desc', universe: 'all' });
});

it('legacy redirects preserve empty values and ambiguous repeats without running', async () => {
  await LegacyScreenersRoute.default({ searchParams: Promise.resolve({ left: ['roic','roe'], right: '' }) });
  expect(mocks.redirect).toHaveBeenLastCalledWith('/screener?tab=filtros&left=roic&left=roe&right=');
  const ambiguous = dom(await renderPage({ left: ['roic','roe'], right: '0.15' }));
  expect(ambiguous.querySelector('[role="alert"]')).not.toBeNull();
  const empty = dom(await renderPage({ left: 'roic', right: '' }));
  expect(empty.querySelector('[role="alert"]')).not.toBeNull();
  expect(mocks.runAdHocScreen).not.toHaveBeenCalled();
});
