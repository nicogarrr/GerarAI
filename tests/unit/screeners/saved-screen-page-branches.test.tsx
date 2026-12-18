import { prerender } from 'react-dom/static';
import { beforeEach, describe, expect, it, vi } from 'vitest';

// Cobertura de ramas de app/(root)/screeners/[screenId]/page.tsx (puerta
// >=85% por archivo, auditoría nov-2026: la página no tenía ningún test que
// la ejecutara). Variantes: id inválido y pantalla inexistente (notFound),
// nombre ausente (fallback), métricas sin dato, explicación del 0
// coincidencias, singular/plural de empresas y coincidencias, insignias de
// nuevo match/rank, campos que faltan por fila y criterios con y sin
// missing_fields. Además guarda el área de toque 44x44 del enlace del
// ticker en móvil (375px, auditoría 30-nov-2026: 52-72x21px).
const mocks = vi.hoisted(() => ({
  locale: 'es',
  getScreenerWorkspace: vi.fn(),
  runSavedScreen: vi.fn(),
  notFound: vi.fn(() => {
    throw new Error('NEXT_NOT_FOUND');
  }),
}));

vi.mock('next/headers', () => ({
  cookies: async () => ({ get: () => ({ value: mocks.locale }) }),
  headers: async () => new Headers(),
}));
vi.mock('next/navigation', () => ({
  notFound: mocks.notFound,
}));
vi.mock('@/lib/actions/research-tools.actions', () => ({
  getScreenerWorkspace: mocks.getScreenerWorkspace,
  runSavedScreen: mocks.runSavedScreen,
}));

import SavedScreenResultsPage, { generateMetadata } from '@/app/(root)/screeners/[screenId]/page';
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

async function renderPage(screenId: string) {
  const page = await SavedScreenResultsPage({ params: Promise.resolve({ screenId }) });
  const { prelude } = await prerender(page);
  return new Response(prelude).text();
}

beforeEach(() => {
  mocks.locale = 'es';
  for (const key of ['getScreenerWorkspace', 'runSavedScreen', 'notFound'] as const) {
    mocks[key].mockClear();
  }
  mocks.getScreenerWorkspace.mockResolvedValue({
    metrics: [],
    screens: [{ id: 1, name: 'Calidad' }],
  });
});

describe('/screeners/[screenId]: cobertura de ramas', () => {
  it('id que no es entero positivo (/screeners/abc) termina en notFound', async () => {
    await expect(renderPage('abc')).rejects.toThrow('NEXT_NOT_FOUND');
    expect(mocks.getScreenerWorkspace).not.toHaveBeenCalled();
  });

  it('pantalla que no existe en el workspace termina en notFound', async () => {
    await expect(renderPage('999')).rejects.toThrow('NEXT_NOT_FOUND');
    expect(mocks.runSavedScreen).not.toHaveBeenCalled();
  });

  it('resultado con matches: singular, métricas sin dato, nuevo match, rank y campos que faltan', async () => {
    mocks.runSavedScreen.mockResolvedValueOnce(resultOf({
      ranking_formula: 'roic',
      company_count: 1,
      match_count: 1,
      metrics_without_data: ['wacc'],
      new_match_company_ids: [11],
      results: [
        rowOf({
          missing_fields: ['wacc'],
          criteria: [
            { left: 'roic', operator: '>=', right: 'wacc', passed: false, missing_fields: ['wacc'] },
            { left: 'pe', operator: '<', right: '15', passed: true },
          ],
        }),
        rowOf({ company_id: 12, ticker: 'BBB', name: 'Beta', rank_value: null }),
      ],
    }));
    const html = await renderPage('1');
    expect(html).toContain('Calidad');
    expect(html).toContain('Ninguna empresa tiene dato de');
    expect(html).toContain('AAA');
    expect(html).toContain('BBB');
    // Enlace del ticker: 44x44 reales en móvil, halo solo en escritorio.
    expect(html).toContain('max-sm:min-h-11');
    expect(html).toContain('max-sm:before:content-none');
  });

  it('0 coincidencias por falta de dato: aviso honesto, plural y nombre de reserva', async () => {
    mocks.getScreenerWorkspace.mockResolvedValueOnce({
      metrics: [],
      screens: [{ id: 1, name: '' }],
    });
    mocks.runSavedScreen.mockResolvedValueOnce(resultOf({
      company_count: 2,
      match_count: 0,
      results: [
        rowOf({ matched: false, criteria: [
          { left: 'roic', operator: '>=', right: 'wacc', passed: false, missing_fields: ['wacc'] },
        ] }),
      ],
    }));
    const html = await renderPage('1');
    expect(html).toContain('Filtro guardado');
    expect(html).toContain('Sin coincidencias por falta de dato');
    expect(html).not.toContain('Ninguna empresa cumple este filtro');
  });

  it.each([
    ['es', 'sin dato en 2 de 2 empresas', 'sin dato en 3 de 2 empresas'],
    ['en', 'no data in 2 of 2 companies', 'no data in 3 of 2 companies'],
  ])('recuenta por empresa, no por criterios repetidos (%s)', async (locale, expected, impossible) => {
    mocks.locale = locale;
    const missing = { left: 'roic', operator: '>=' as const, right: 'wacc', passed: false, missing_fields: ['wacc'] };
    mocks.runSavedScreen.mockResolvedValueOnce(resultOf({
      company_count: 2,
      match_count: 0,
      results: [
        rowOf({ matched: false, criteria: [missing, { ...missing, left: 'net_margin' }] }),
        rowOf({ company_id: 12, ticker: 'BBB', matched: false, criteria: [missing] }),
      ],
    }));
    const html = await renderPage('1');
    const alert = new DOMParser().parseFromString(html, 'text/html').querySelector('[role="alert"]');
    expect(alert?.textContent).toContain(expected);
    expect(alert?.textContent).not.toContain(impossible);
  });

  it('sin resultados y sin datos ausentes no pinta ningún aviso', async () => {
    mocks.runSavedScreen.mockResolvedValueOnce(resultOf({
      company_count: 2,
      match_count: 0,
      results: [],
    }));
    const html = await renderPage('1');
    expect(html).not.toContain('role="alert"');
    expect(html).toContain('Calidad');
  });

  it('criterio sin dato o no evaluable dice SIN DATO, no NO CUMPLE; el incumplimiento real sigue diciendo NO CUMPLE', async () => {
    mocks.runSavedScreen.mockResolvedValueOnce(resultOf({
      company_count: 1,
      match_count: 1,
      results: [
        rowOf({ matched: true, criteria: [
          { left: 'net_debt_to_ebitda', operator: '<=', right: '2', passed: false, missing_fields: ['net_debt'] },
          { left: 'fcf_margin', operator: '>', right: '0.1', passed: false, status: 'unevaluable' },
          { left: 'pe', operator: '<', right: '15', passed: false, left_value: '30', right_value: '15' },
        ] }),
      ],
    }));
    const html = await renderPage('1');
    expect(html.match(/SIN DATO/g)).toHaveLength(2);
    expect(html.match(/NO CUMPLE/g)).toHaveLength(1);
  });

  it('marca «valor extraordinario» el criterio con valor fuera de lo plausible y sigue cumpliendo', async () => {
    mocks.runSavedScreen.mockResolvedValueOnce(resultOf({
      company_count: 2,
      match_count: 2,
      results: [
        rowOf({ matched: true, criteria: [
          { left: 'net_margin', operator: '>=', right: '0.15', passed: true, left_value: '3.951', extraordinary: true },
        ] }),
        rowOf({ company_id: 12, ticker: 'BBB', name: 'Beta', matched: true, criteria: [
          { left: 'net_margin', operator: '>=', right: '0.15', passed: true, left_value: '0.2' },
        ] }),
      ],
    }));
    const html = await renderPage('1');
    expect(html.match(/valor extraordinario/g)).toHaveLength(1);
    expect(html.match(/CUMPLE/g)).toHaveLength(2);
  });

  it('usa el símbolo y el umbral de porcentaje con el locale del filtro guardado', async () => {
    mocks.locale = 'en';
    mocks.runSavedScreen.mockResolvedValueOnce(resultOf({ results: [
      rowOf({ criteria: [{ left: 'net_margin', operator: '>=', right: '0.125', left_value: '0.25', passed: true }] }),
    ] }));
    const html = await renderPage('1');
    const text = new DOMParser().parseFromString(html, 'text/html').body.textContent;
    expect(text?.replace(/\s+/g, ' ')).toContain('Net margin 25.00% ≥ 12.50%');
  });

  it('explica el cero real y enlaza a volver a los filtros sin anunciar un error', async () => {
    mocks.runSavedScreen.mockResolvedValueOnce(resultOf({ match_count: 0 }));
    const html = await renderPage('1');
    const doc = new DOMParser().parseFromString(html, 'text/html');
    expect(doc.body.textContent).toContain('Ninguna empresa cumple este filtro');
    expect([...doc.querySelectorAll('a[href="/screener?tab=filtros"]')].map((link) => link.textContent?.trim())).toContain('Limpiar el filtro');
    expect(doc.querySelector('[role="alert"]')).toBeNull();
  });

  it('generateMetadata usa el título propio de filtro guardado', async () => {
    const metadata = await generateMetadata();
    expect(metadata.title).toBe('Resultados del filtro guardado');
  });
});
