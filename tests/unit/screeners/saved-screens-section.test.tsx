import { JSDOM } from 'jsdom';
import { prerender } from 'react-dom/static';
import { beforeEach, describe, expect, it, vi } from 'vitest';

// A11 (vivo, «Mis filtros» no cambia de vista): en /screener?tab=filtros la
// sección «Filtros guardados» quedaba dentro del Suspense del workspace —
// con el motor lento solo se veían esqueletos, sin lista ni mensaje de
// vacío, y el ancla #filtros-guardados ni existía para el salto de la
// pestaña. Ahora la sección tiene su propio Suspense y su propia lectura
// (getSavedScreens): el <section id="filtros-guardados"> existe desde el
// primer pintado y la lista (o el vacío declarado) resuelve por su cuenta.
const mocks = vi.hoisted(() => ({
  locale: 'es',
  getScreenerMetrics: vi.fn(),
  getSavedScreens: vi.fn(),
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
  usePathname: () => '/screener',
}));
vi.mock('react-dom', async (original) => ({ ...(await original<typeof import('react-dom')>()), useFormStatus: () => ({ pending: false }) }));
vi.mock('@/lib/actions/research-tools.actions', () => ({
  createCustomMetricResult: vi.fn(),
  createSavedScreenResult: vi.fn(),
  updateSavedScreenResult: vi.fn(),
  deleteSavedScreen: vi.fn(),
  getScreenerMetricCoverage: mocks.getScreenerMetricCoverage,
  getScreenerMetrics: mocks.getScreenerMetrics,
  getSavedScreens: mocks.getSavedScreens,
  runAdHocScreen: mocks.runAdHocScreen,
}));

import ScreenerPage from '@/app/(root)/screener/page';
import type { SavedScreen } from '@/lib/actions/research-tools.actions';

const screenOf = (over: Partial<SavedScreen> = {}): SavedScreen => ({
  id: 7,
  name: 'Calidad cara',
  description: 'ROIC alto con margen de seguridad',
  criteria: [{ left: 'roic', operator: '>', right: '0.15' }],
  ranking_formula: 'roic',
  ranking_direction: 'desc',
  alerts_enabled: true,
  new_matches_today: 0,
  last_run_at: '2026-12-10',
  ...over,
} as SavedScreen);

async function renderWorkspace() {
  const page = await ScreenerPage({ searchParams: Promise.resolve({ tab: 'filtros' }) });
  const { prelude } = await prerender(page);
  const html = await new Response(prelude).text();
  // React streams this Suspense segment separately. Execute its inline
  // insertion scripts against isolated synthetic markup, not just a DOM parse.
  const rendered = new JSDOM(html, { runScripts: 'dangerously', pretendToBeVisual: true });
  await new Promise<void>((resolve) => rendered.window.requestAnimationFrame(() => rendered.window.requestAnimationFrame(() => resolve())));
  const doc = new DOMParser().parseFromString(rendered.serialize(), 'text/html');
  rendered.window.close();
  return doc;
}

beforeEach(() => {
  mocks.locale = 'es';
  for (const key of ['getScreenerMetrics', 'getSavedScreens', 'getScreenerMetricCoverage', 'runAdHocScreen'] as const) mocks[key].mockClear();
  mocks.getScreenerMetrics.mockResolvedValue([]);
  mocks.getSavedScreens.mockResolvedValue([]);
  mocks.getScreenerMetricCoverage.mockResolvedValue(null);
});

describe('/screener?tab=filtros: sección «Filtros guardados»', () => {
  it('el ancla existe desde el primer pintado y el vacío se declara', async () => {
    const doc = await renderWorkspace();
    const section = doc.querySelector('section#filtros-guardados');
    expect(section).not.toBeNull();
    expect(section!.querySelector('h2')!.textContent).toBe('Filtros guardados');
    expect(section!.textContent).toContain('Aún no hay filtros guardados.');
    expect(mocks.getSavedScreens).toHaveBeenCalledTimes(1);
  });

  it('con filtros guardados muestra la lista con enlace de ejecución', async () => {
    mocks.getSavedScreens.mockResolvedValue([screenOf()]);
    const doc = await renderWorkspace();
    const section = doc.querySelector('section#filtros-guardados')!;
    expect(section.textContent).toContain('Calidad cara');
    expect(section.textContent).toContain('ROIC alto con margen de seguridad');
    expect(section.querySelector('a[href="/screeners/7"]')).not.toBeNull();
    expect(section.textContent).not.toContain('Aún no hay filtros guardados.');
  });

  it('editar un filtro guardado usa el constructor visual, sin JSON en crudo', async () => {
    mocks.getSavedScreens.mockResolvedValue([screenOf({
      criteria: [
        { left: 'roic', operator: '>', right: '0.15' },
        { left: 'pe', operator: '<', right: '15' },
      ],
    })]);
    const doc = await renderWorkspace();
    const section = doc.querySelector('section#filtros-guardados')!;
    expect(section.querySelector('textarea[name="criteria_json"]')).toBeNull();
    expect(section.textContent).not.toContain('Criterios (JSON)');
    // Los dos criterios vienen precargados en campos left/operator/right.
    expect(section.querySelector('input[name="left"]')?.getAttribute('value')).toBe('roic');
    expect(section.querySelector('input[name="left_2"]')?.getAttribute('value')).toBe('pe');
    expect(section.querySelector('input[name="right"]')?.getAttribute('value')).toBe('0.15');
    expect(section.querySelector('input[name="ranking_formula"]')?.getAttribute('value')).toBe('roic');
  });

  it.each([['es', 'No se pudieron cargar los filtros guardados.', 'No se pudo cargar el constructor de filtros.'], ['en', 'Could not load saved filters.', 'Could not load the filter builder.']])('un error de guardados es local (%s)', async (locale, savedError, builderError) => {
    mocks.locale = locale;
    mocks.getSavedScreens.mockRejectedValue(new Error('synthetic saved-screen failure'));
    const section = (await renderWorkspace()).querySelector('section#filtros-guardados')!;
    expect(section.querySelector('[role="alert"]')?.textContent).toContain(savedError);
    expect(section.ownerDocument.querySelector('form[method="get"]')).not.toBeNull();
    expect(section.ownerDocument.body.textContent).not.toContain(builderError);
    expect(section.textContent).not.toContain('Aún no hay filtros guardados.');
  });

  it.each([['es', 'No se pudo cargar el constructor de filtros.', 'No se pudieron cargar los filtros guardados.'], ['en', 'Could not load the filter builder.', 'Could not load saved filters.']])('la lista resuelve aunque las métricas fallen (%s)', async (locale, builderError, savedError) => {
    mocks.locale = locale;
    mocks.getScreenerMetrics.mockRejectedValue(new Error('metricas caidas'));
    mocks.getSavedScreens.mockResolvedValue([screenOf({ name: 'Solo guardados' })]);
    const doc = await renderWorkspace();
    const section = doc.querySelector('section#filtros-guardados')!;
    expect(section.textContent).toContain('Solo guardados');
    expect(doc.body.textContent).toContain(builderError);
    expect(doc.body.textContent).not.toContain(savedError);
  });
});
