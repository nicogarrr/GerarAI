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
  for (const key of ['getScreenerWorkspace', 'getScreenerMetricCoverage', 'runAdHocScreen'] as const) mocks[key].mockReset();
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

  it('abrir el preset tras una corrida con ranking ejecuta sin el ranking anterior y muestra otro resultado', async () => {
    const preset = SCREENER_PRESETS[0];
    const query = Object.fromEntries(new URL(screenerPresetHref(preset), 'https://example.test').searchParams);
    const rankedQuery = { ...query, ranking: 'roe', direction: 'asc' };
    mocks.runAdHocScreen.mockResolvedValueOnce(resultOf({ ranking_formula: 'roe', ranking_direction: 'asc', results: [rowOf({ ticker: 'OLD' })] }));
    mocks.runAdHocScreen.mockResolvedValueOnce(resultOf({ results: [rowOf({ ticker: 'NEW' })] }));
    const ranked = dom(await renderPage(rankedQuery));
    const unranked = dom(await renderPage(query));
    const ranking = (doc: Document) => doc.querySelector<HTMLInputElement>('form[method="get"] input[name="ranking"]')?.value;
    expect(ranking(ranked)).toBe('roe');
    expect(ranking(unranked)).toBe('');
    expect(mocks.runAdHocScreen).toHaveBeenNthCalledWith(1, { ...query, rankingFormula: 'roe', rankingDirection: 'asc' });
    expect(mocks.runAdHocScreen).toHaveBeenNthCalledWith(2, { ...query, rankingFormula: undefined, rankingDirection: 'desc' });
    expect(ranked.querySelector('a[href="/research/OLD"]')).not.toBeNull();
    expect(unranked.querySelector('a[href="/research/NEW"]')).not.toBeNull();
    expect(unranked.querySelector('a[href="/research/OLD"]')).toBeNull();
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


describe('/screeners: ejecución y desconexión', () => {
  const query = { left: 'roic', operator: '>=', right: '0.15', ranking: 'roe', direction: 'asc', pagina: '2' };
  const retry = '/screeners?left=roic&operator=%3E%3D&right=0.15&ranking=roe&direction=asc&pagina=2';
  const offline = () => new AppError('Backend offline', 'RESEARCH_API_ERROR', 503);
  const notices = (doc: Document) => [...doc.querySelectorAll('h1')].filter((h) => h.textContent?.includes('no está disponible'));
  const retries = (doc: Document) => [...doc.querySelectorAll('a')].filter((a) => a.textContent?.includes('Reintentar'));

  it('una caída del workspace vence a una ejecución pendiente y deja un único aviso con el filtro original', async () => {
    mocks.getScreenerWorkspace.mockRejectedValueOnce(offline());
    mocks.runAdHocScreen.mockReturnValueOnce(new Promise(() => {}));
    const doc = dom(await renderPage(query));
    expect(notices(doc)).toHaveLength(1);
    expect(retries(doc).map((a) => a.getAttribute('href'))).toEqual([retry]);
    expect(doc.querySelectorAll('main')).toHaveLength(1);
    expect(doc.querySelector('section[aria-hidden="true"]')).toBeNull();
    expect(mocks.getScreenerWorkspace).toHaveBeenCalledTimes(1);
  });

  it('una caída de la ejecución conserva una única acción de reintento si el workspace también cae', async () => {
    mocks.getScreenerWorkspace.mockImplementationOnce(() => Promise.resolve().then(() => { throw offline(); }));
    mocks.runAdHocScreen.mockRejectedValueOnce(offline());
    const doc = dom(await renderPage(query));
    expect(notices(doc)).toHaveLength(1);
    expect(retries(doc).map((a) => a.getAttribute('href'))).toEqual([retry]);
  });

  it('un error del filtro que llega primero no oculta después la caída del workspace', async () => {
    mocks.getScreenerWorkspace.mockImplementationOnce(async () => {
      for (let i = 0; i < 5; i++) await Promise.resolve();
      throw offline();
    });
    mocks.runAdHocScreen.mockRejectedValueOnce(new AppError('Fórmula no válida', 'VALIDATION_ERROR', 400));
    const doc = dom(await renderPage(query));
    expect(doc.querySelector('[role="alert"]')).not.toBeNull();
    expect(notices(doc)).toHaveLength(1);
    expect(retries(doc).map((a) => a.getAttribute('href'))).toEqual([retry, retry]);
  });

  it('no convierte un 403 del workspace en un error del filtro ni en desconexión', async () => {
    const forbidden = new AppError('Sin permiso para el workspace', 'RESEARCH_API_ERROR', 403);
    mocks.getScreenerWorkspace.mockRejectedValueOnce(forbidden);
    mocks.runAdHocScreen.mockResolvedValueOnce(resultOf({ results: [rowOf()] }));
    const doc = dom(await renderPage(query));
    expect(doc.querySelector('a[href="/research/AAA"]')).not.toBeNull();
    expect(doc.querySelector('template[data-msg*="Sin permiso para el workspace"]')).not.toBeNull();
    expect(doc.querySelector('[role="alert"]')).toBeNull();
    expect(notices(doc)).toHaveLength(0);
    expect(mocks.runAdHocScreen).toHaveBeenCalledTimes(1);
  });

  it('un 403 del workspace llega antes que el resultado y no se presenta como caída del backend', async () => {
    const forbidden = new AppError('Sin permiso para el workspace', 'RESEARCH_API_ERROR', 403);
    let finishWorkspace!: (error: unknown) => void;
    const workspace = new Promise<never>((_, reject) => { finishWorkspace = reject; });
    let finishExecution!: (result: ScreenResult) => void;
    const execution = new Promise<ScreenResult>((resolve) => { finishExecution = resolve; });
    mocks.getScreenerWorkspace.mockReturnValueOnce(workspace);
    mocks.runAdHocScreen.mockReturnValueOnce(execution);
    const page = await ScreenersPage({ searchParams: Promise.resolve(query) });
    const seen: unknown[] = [];
    const rendering = prerender(page, {
      onError(error) {
        seen.push(error);
        // El resultado sigue pendiente hasta que React recibe el error del workspace.
        if (error === forbidden) finishExecution(resultOf({ results: [rowOf()] }));
      },
    });
    finishWorkspace(forbidden);
    const { prelude } = await rendering;
    const doc = dom(await new Response(prelude).text());
    expect(seen).toEqual([forbidden]);
    expect(doc.querySelector('a[href="/research/AAA"]')).not.toBeNull();
    expect(doc.querySelector('[role="alert"]')).toBeNull();
    expect(notices(doc)).toHaveLength(0);
    expect(retries(doc)).toHaveLength(0);
  });

  it('sin ejecutar muestra la caída del workspace sin iniciar una ejecución', async () => {
    mocks.getScreenerWorkspace.mockRejectedValueOnce(offline());
    const doc = dom(await renderPage({}));
    expect(notices(doc)).toHaveLength(1);
    expect(retries(doc).map((a) => a.getAttribute('href'))).toEqual(['/screeners']);
    expect(mocks.runAdHocScreen).not.toHaveBeenCalled();
  });
});
