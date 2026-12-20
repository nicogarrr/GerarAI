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
  getScreenerMetrics: vi.fn(),
  getScreenerMetricCoverage: vi.fn(),
  runAdHocScreen: vi.fn(),
  refresh: vi.fn(),
  replace: vi.fn(),
}));

vi.mock('next/headers', () => ({
  cookies: async () => ({ get: () => ({ value: mocks.locale }) }),
  headers: async () => new Headers(),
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
  getScreenerMetrics: mocks.getScreenerMetrics,
  getSavedScreens: vi.fn(async () => []),
  runAdHocScreen: mocks.runAdHocScreen,
}));

vi.mock('@/components/ui/ExportCsvButton', () => ({
  ExportTableButtons: ({ rows }: { rows: string[][] }) => <output id="test-export">{JSON.stringify(rows)}</output>,
}));

import { ScreenersWorkspace as ScreenersPage } from '@/components/screeners/ScreenersWorkspace';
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
  for (const key of ['getScreenerMetrics', 'getScreenerMetricCoverage', 'runAdHocScreen'] as const) {
    mocks[key].mockClear();
  }
  mocks.getScreenerMetrics.mockResolvedValue([]);
  mocks.getScreenerMetricCoverage.mockResolvedValue(null);
});

describe('/screener?tab=filtros ad-hoc: marca «valor extraordinario»', () => {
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
    expect(new DOMParser().parseFromString(html, 'text/html').querySelector('tbody')?.textContent?.match(/valor extraordinario/g)).toHaveLength(1);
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


describe('universo y fechas junto al resultado', () => {
  it.each([
    ['es', 'all', 'Universo del motor', 'Fechas de datos de las coincidencias:'],
    ['en', 'all', 'Engine universe', 'Data dates for matching companies:'],
    ['es', 'watchlist', 'Solo Seguimiento en el motor', 'Fechas de datos de las coincidencias:'],
  ] as const)('junto al recuento conserva alcance, fechas y faltantes (%s, %s)', async (locale, universe, scope, dates) => {
    mocks.locale = locale;
    mocks.runAdHocScreen.mockResolvedValueOnce(resultOf({
      universe, company_count: 2139, match_count: 2, results: [
        rowOf({ latest_data_at: '2026-10-03', oldest_data_at: '2009-09-25' }),
        rowOf({ company_id: 12, latest_data_at: null, oldest_data_at: null }),
        rowOf({ company_id: 13, matched: false, latest_data_at: '2026-12-16' }),
      ],
    }));
    const parsed = new DOMParser().parseFromString(await renderPage({ left: 'roic', operator: '>=', right: '0.15', universo: universe }), 'text/html');
    const title = [...parsed.querySelectorAll('h2')].find((h) => h.textContent === (locale === 'en' ? 'Filter results' : 'Resultados del filtro'));
    const introduction = title?.parentElement;
    expect(introduction?.textContent).toContain(scope);
    expect(introduction?.textContent).toContain(dates);
    expect(introduction?.textContent).toMatch(/2009.*2026/);
    expect(introduction?.textContent).not.toMatch(/16 dic|Dec 16/);
    expect(introduction?.textContent).toMatch(/1 empresa sin fecha|1 company with no declared data date/);
  });

  it.each([
    ['es', 'Último dato conocido entre las coincidencias', 'Rango incompleto'],
    ['en', 'Latest known data date among matches', 'Incomplete range'],
  ] as const)('con solo fecha reciente no inventa el extremo antiguo (%s)', async (locale, onlyLatest, incomplete) => {
    mocks.locale = locale;
    mocks.runAdHocScreen.mockResolvedValueOnce(resultOf({
      universe: 'all', company_count: 2139, match_count: 2, results: [
        rowOf({ latest_data_at: '2026-11-29', oldest_data_at: null }),
        rowOf({ company_id: 12, latest_data_at: '2026-11-20', oldest_data_at: null }),
      ],
    }));
    const parsed = new DOMParser().parseFromString(await renderPage({ left: 'roic', operator: '>=', right: '0.15' }), 'text/html');
    const title = [...parsed.querySelectorAll('h2')].find((h) => h.textContent === (locale === 'en' ? 'Filter results' : 'Resultados del filtro'));
    const introduction = title?.parentElement;
    expect(introduction?.textContent).toContain(onlyLatest);
    expect(introduction?.textContent).toMatch(/29 nov 2026|Nov 29, 2026/);
    // No «del 29 nov 2026 al 29 nov 2026»: un solo extremo conocido no es un rango.
    expect(introduction?.textContent).not.toMatch(/del .+ al |from .+ to /);
    // Ninguna fila declara el extremo antiguo: lo dice la propia frase
    // «solo reciente», sin el aviso de rango incompleto (ese es para
    // cuando solo parte de las filas carece de una fecha).
    expect(introduction?.textContent).not.toContain(incomplete);
  });

  it.each([
    ['es', 'Rango incompleto: 1 empresa no declara una de las dos fechas.'],
    ['en', 'Incomplete range: 1 company does not declare one of the two dates.'],
  ] as const)('con un extremo ausente en parte de las filas avisa de rango incompleto (%s)', async (locale, warning) => {
    mocks.locale = locale;
    mocks.runAdHocScreen.mockResolvedValueOnce(resultOf({
      match_count: 2, results: [
        rowOf({ latest_data_at: '2026-10-03', oldest_data_at: '2009-09-25' }),
        rowOf({ company_id: 12, latest_data_at: '2026-11-29', oldest_data_at: null }),
      ],
    }));
    const parsed = new DOMParser().parseFromString(await renderPage({ left: 'roic', operator: '>=', right: '0.15' }), 'text/html');
    const title = [...parsed.querySelectorAll('h2')].find((h) => h.textContent === (locale === 'en' ? 'Filter results' : 'Resultados del filtro'));
    const introduction = title?.parentElement;
    expect(introduction?.textContent).toMatch(/2009.*2026/);
    expect(introduction?.textContent).toContain(warning);
  });

  it('con solo fecha antigua declara ese extremo y no la reciente', async () => {
    mocks.runAdHocScreen.mockResolvedValueOnce(resultOf({
      match_count: 2, results: [
        rowOf({ latest_data_at: null, oldest_data_at: '2018-03-01' }),
        rowOf({ company_id: 12, latest_data_at: null, oldest_data_at: '2020-07-01' }),
      ],
    }));
    const parsed = new DOMParser().parseFromString(await renderPage({ left: 'roic', operator: '>=', right: '0.15' }), 'text/html');
    const title = [...parsed.querySelectorAll('h2')].find((h) => h.textContent === 'Resultados del filtro');
    const introduction = title?.parentElement;
    expect(introduction?.textContent).toContain('Dato más antiguo conocido entre las coincidencias');
    expect(introduction?.textContent).toMatch(/2018/);
    expect(introduction?.textContent).not.toMatch(/del .+ al /);
  });
});

it.each(['es', 'en'] as const)('no muestra ni exporta extremos invertidos o imposibles (%s)', async (locale) => {
  mocks.locale = locale;
  mocks.runAdHocScreen.mockResolvedValueOnce(resultOf({
    match_count: 3,
    results: [
      rowOf({ latest_data_at: '2021-01-03', oldest_data_at: '2025-11-27' }),
      rowOf({ company_id: 12, ticker: 'BBB', latest_data_at: '2026-02-30', oldest_data_at: '2020-12-31' }),
      rowOf({ company_id: 13, ticker: 'CCC', latest_data_at: '2026-11-05', oldest_data_at: '2024-06-02' }),
    ],
  }));
  const parsed = new DOMParser().parseFromString(await renderPage({ left: 'roic', operator: '>=', right: '0.15' }), 'text/html');
  const row = (symbol: string) => [...parsed.querySelectorAll('tbody tr')].find((r) => r.querySelector('a')?.textContent === symbol)?.textContent;
  expect(row('AAA')).not.toMatch(/2021|2025/);
  expect(row('BBB')).toContain('2020');
  expect(row('BBB')).not.toContain('2026');
  expect(row('CCC')).toMatch(/2026.*2024/);
  const values = JSON.parse(parsed.querySelector('#test-export')?.textContent ?? '[]');
  const unavailable = locale === 'en' ? 'N/A' : 'N/D';
  expect(values[0].slice(6, 8)).toEqual([unavailable, unavailable]);
  expect(values[1][6]).toBe(unavailable);
  expect(values[1][7]).toContain('2020');
  expect(values[2].slice(6, 8).join(' ')).toMatch(/2026.*2024/);
});

describe('/screeners: recuperación del workspace', () => {
  const workspaceFailure = 'No se pudo cargar el constructor de filtros.';

  it('sin ejecución no dice que el screener no se pudo ejecutar', async () => {
    mocks.getScreenerMetrics.mockRejectedValueOnce(new Error('workspace response invalid'));
    const html = await renderPage({});
    expect(html).toContain(workspaceFailure);
    expect(html).not.toContain('No se pudo ejecutar el screener.');
    expect(mocks.runAdHocScreen).not.toHaveBeenCalled();
  });

  it('mantiene los resultados independientes y ofrece reintentar el workspace sin reconstruir la URL', async () => {
    mocks.getScreenerMetrics.mockRejectedValueOnce(new Error('workspace response invalid'));
    mocks.runAdHocScreen.mockResolvedValueOnce(resultOf({ results: [rowOf()] }));
    const html = await renderPage({ left: 'net_margin', right: '0.1', pagina: '2', source: 'preset' });
    expect(html).toContain('Alpha');
    expect(html).toContain(workspaceFailure);
    expect(html).not.toContain('No se pudo ejecutar el screener.');
    expect(html).toMatch(/<button[^>]*type="button"[^>]*>(?:(?!<\/button>).)*Reintentar/s);
  });
});

describe('/screener?tab=filtros: puntuación transversal (pro_score P9)', () => {
  it('pinta la puntuación con sus criterios y N/D cuando no puntúa', async () => {
    mocks.runAdHocScreen.mockResolvedValueOnce(resultOf({
      match_count: 2,
      results: [
        rowOf({ pro_score: { score_0_100: 72.4, coverage: 0.75, scored_criteria: 3, total_criteria: 4 } }),
        rowOf({ company_id: 12, ticker: 'BBB', name: 'Beta', pro_score: { score_0_100: null, coverage: 0.25, scored_criteria: 1, total_criteria: 4 } }),
      ],
    }));
    const html = await renderPage({ left: 'net_margin', operator: '>', right: '0.1' });
    expect(html).toContain('Puntuación');
    expect(html).toContain('72');
    expect(html).toContain('3/4 criterios');
    expect(html).not.toContain('1/4 criterios');
  });
});


describe('/screener?tab=filtros: paginación y limpieza', () => {
  const query = { left: 'net_margin', operator: '>', right: '0.1', ranking: 'roe', direction: 'asc' };
  const matchingRows = Array.from({ length: 26 }, (_, index) => rowOf({
    company_id: index + 1, ticker: `FIXTURE${index + 1}`,
  }));
  const result = resultOf({ results: matchingRows, company_count: 26, match_count: 26 });
  const paramsOf = (link: Element) => new URL(link.getAttribute('href') ?? '', 'http://localhost');
  const resultsOf = (html: string) => {
    const parsed = new DOMParser().parseFromString(html, 'text/html');
    const heading = Array.from(parsed.querySelectorAll('h2')).find((h) => h.textContent === 'Resultados del filtro');
    return heading?.closest('section');
  };

  it('la página siguiente conserva exactamente el filtro y el ranking', async () => {
    mocks.runAdHocScreen.mockResolvedValueOnce(result);
    const section = resultsOf(await renderPage(query));
    expect(section?.querySelectorAll('tbody tr')).toHaveLength(25);
    const next = Array.from(section?.querySelectorAll('nav a') ?? []).find((link) => link.textContent === 'Siguiente');
    expect(next).toBeDefined();
    expect(Object.fromEntries(paramsOf(next!).searchParams)).toEqual({ tab: 'filtros', ...query, pagina: '2' });
  });

  it('desde la última página permite limpiar sin arrastrar filtro, ranking ni página', async () => {
    mocks.runAdHocScreen.mockResolvedValueOnce(result);
    const section = resultsOf(await renderPage({ ...query, pagina: '2' }));
    expect(section?.querySelectorAll('tbody tr')).toHaveLength(1);
    expect(section?.querySelector('tbody')?.textContent).toContain('FIXTURE26');
    const clear = Array.from(section?.querySelectorAll('a') ?? []).filter((link) => link.textContent === 'Limpiar el filtro');
    expect(clear.map((link) => link.getAttribute('href'))).toEqual(['/screener?tab=filtros']);
    mocks.runAdHocScreen.mockClear();
    const reset = await renderPage({});
    expect(resultsOf(reset)).toBeUndefined();
    expect(mocks.runAdHocScreen).not.toHaveBeenCalled();
  });
});
