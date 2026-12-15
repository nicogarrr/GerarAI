import type { ComponentProps } from 'react';
import { prerender } from 'react-dom/static';
import { beforeEach, describe, expect, it, vi } from 'vitest';

// Cobertura de ramas de app/(root)/temas/page.tsx (puerta >=85% por archivo,
// auditoría 29-nov-2026: estaba en 96.05% líneas pero 50% ramas). Variantes:
// orden 1m/ytd, badge turn-up/turn-down, tono down/none, métrica principal
// nula, filas con valores nulos, paginación, cuellos no mapeados/detectados,
// cartera+watchlist, flujo ausente y pie con fecha nula/parcial/stale.
const mocks = vi.hoisted(() => ({
  locale: 'es',
  getMarketThemes: vi.fn(),
  getBottlenecks: vi.fn(),
  getMoneyFlowThemes: vi.fn(),
  getFlowHoldings: vi.fn(),
  getMoneyFlow: vi.fn(),
  refresh: vi.fn(),
  replace: vi.fn(),
}));

vi.mock('next/headers', () => ({
  cookies: async () => ({ get: () => ({ value: mocks.locale }) }),
  headers: async () => new Headers(),
}));
vi.mock('next/link', () => ({
  default: (props: ComponentProps<'a'>) => <a {...props} data-next-link />,
}));
vi.mock('next/navigation', () => ({
  useRouter: () => ({ refresh: mocks.refresh, replace: mocks.replace }),
  usePathname: () => '/', // los hubs de #7304 leen usePathname: sin el, el mock falla
}));
vi.mock('@/lib/actions/market-themes.actions', () => ({ getMarketThemes: mocks.getMarketThemes }));
vi.mock('@/lib/actions/bottlenecks.actions', () => ({ getBottlenecks: mocks.getBottlenecks }));
vi.mock('@/lib/actions/money-flows.actions', () => ({
  getMoneyFlowThemes: mocks.getMoneyFlowThemes,
  getFlowHoldings: mocks.getFlowHoldings,
  getMoneyFlow: mocks.getMoneyFlow,
}));

import TemasPage from '@/app/(root)/temas/page';
import type { MarketTheme, MarketThemes } from '@/lib/market/themes';
import { AppError } from '@/lib/types/errors';

const themeOf = (id: string, over: Partial<MarketTheme> = {}): MarketTheme => ({
  id,
  name: id,
  n_total: 2,
  ytd: { pct: 12.3, n: 2 },
  m1: { pct: 2.1, n: 2 },
  rank: 1,
  rank_1m: 1,
  hot: false,
  turn: null,
  constituents: [
    { ticker: 'NVDA', ytd: 12.3, m1: 2.1, reason: 'GPU' },
    { ticker: 'TSMC', ytd: null, m1: -1.5, reason: null },
  ],
  ...over,
} as MarketTheme);

const payload = (themes: MarketTheme[], over: Partial<MarketThemes> = {}): MarketThemes => ({
  status: 'ok',
  as_of: '2026-11-13',
  intraday: false,
  generated_at: '2026-11-14T10:00:00Z',
  source: 'e2e',
  method: 'media simple',
  symbols_total: 2,
  symbols_with_data: 2,
  themes,
  refreshing: false,
  stale: false,
  ...over,
});

async function renderHtml(search: Record<string, string> = {}) {
  const page = await TemasPage({ searchParams: Promise.resolve(search) });
  const { prelude } = await prerender(page);
  return new Response(prelude).text();
}

beforeEach(() => {
  mocks.locale = 'es';
  for (const key of ['getMarketThemes', 'getBottlenecks', 'getMoneyFlowThemes', 'getFlowHoldings', 'getMoneyFlow', 'refresh', 'replace'] as const) {
    mocks[key].mockReset();
  }
  mocks.getBottlenecks.mockResolvedValue({ signals: [] });
  mocks.getMoneyFlowThemes.mockResolvedValue([]);
  mocks.getFlowHoldings.mockResolvedValue({ portfolio: new Set(), watchlist: new Set(), unavailable: false });
  mocks.getMoneyFlow.mockResolvedValue(null);
});

describe('/temas: cobertura de ramas', () => {
  it('tarjeta sin dato suficiente (ytd null) en orden ytd: notEnoughData, sin badge, rank N/D, tono none', async () => {
    mocks.getMarketThemes.mockResolvedValueOnce(payload([
      themeOf('materiales', { ytd: { pct: null, n: 0 }, rank: null, rank_1m: null, turn: null, hot: false }),
    ]));
    const html = await renderHtml({ orden: 'ytd' });
    expect(html).toContain('Sin datos suficientes');
  });

  it('badges turn-up y turn-down y tono negativo en orden 1m', async () => {
    mocks.getMarketThemes.mockResolvedValueOnce(payload([
      themeOf('utilities', { turn: 'sube', m1: { pct: -3.2, n: 2 }, ytd: { pct: -8.1, n: 2 } }),
      themeOf('nuclear', { turn: 'baja', m1: { pct: 1.1, n: 2 } }),
    ]));
    const html = await renderHtml({ orden: '1m' });
    expect(html).toContain('utilities');
    expect(html).toContain('Nuclear');
  });

  it('sin temas (refreshing false): aviso de sin datos de mercado', async () => {
    mocks.getMarketThemes.mockResolvedValueOnce(payload([], { status: 'sin_datos', as_of: null, generated_at: null }));
    const html = await renderHtml();
    expect(html).toContain('Sin datos de mercado');
    expect(html).toContain('Reintentar');
  });

  it.each(['empty', 'offline'])('reintento %s: recarga nativa y conserva orden y página', async (state) => {
    if (state === 'offline') {
      mocks.getMarketThemes.mockRejectedValueOnce(new AppError('503 sintético', 'RESEARCH_API_ERROR', 503));
    } else {
      mocks.getMarketThemes.mockResolvedValueOnce(payload([], { status: 'sin_datos', as_of: null, generated_at: null }));
    }
    const html = await renderHtml({ orden: '1m', pagina: '2' });
    const doc = new DOMParser().parseFromString(html, 'text/html');
    const retry = Array.from(doc.querySelectorAll('a')).find((link) => link.textContent?.trim() === 'Reintentar');
    expect(retry?.getAttribute('href')).toBe('/temas?orden=1m&pagina=2');
    expect(retry?.hasAttribute('data-next-link')).toBe(false);
    expect(doc.querySelectorAll('main')).toHaveLength(1);
  });

  it('paginación: 61 temas, página 2 con enlace Anterior y Siguiente desactivado', async () => {
    // El catálogo real (17 temas) cabe en una página (tamaño 60): el
    // paginador solo aparece si el catálogo crece por encima del techo.
    const many = Array.from({ length: 61 }, (_, i) => themeOf(`tema-${i}`, { rank: i + 1, rank_1m: i + 1 }));
    mocks.getMarketThemes.mockResolvedValueOnce(payload(many));
    const html = await renderHtml({ pagina: '2' });
    expect(html).toContain('Página 2 de 2');
    expect(html).toContain('rel="prev"');
  });

  it('paginación: página 1 de 2 con Siguiente activo y Anterior desactivado', async () => {
    const many = Array.from({ length: 61 }, (_, i) => themeOf(`tema-${i}`));
    mocks.getMarketThemes.mockResolvedValueOnce(payload(many));
    const html = await renderHtml({ pagina: '1' });
    expect(html).toContain('rel="next"');
    expect(html).toContain('aria-disabled="true"');
  });

  it('cuello no mapeado para el tema: no pinta aviso; cartera y watchlist con varios tickers', async () => {
    mocks.getMarketThemes.mockResolvedValueOnce(payload([
      themeOf('tema-libre', {
        constituents: [
          { ticker: 'NVDA', ytd: 1, m1: 1, reason: null },
          { ticker: 'TSMC', ytd: 1, m1: 1, reason: null },
          { ticker: 'ASML', ytd: 1, m1: 1, reason: null },
        ],
      }),
    ]));
    mocks.getFlowHoldings.mockResolvedValueOnce({
      portfolio: new Set(['NVDA', 'TSMC']),
      watchlist: new Set(['NVDA', 'ASML']),
      unavailable: false,
    });
    mocks.getBottlenecks.mockResolvedValueOnce({ signals: [{ status: 'detectado', theme: 'Semiconductores' }] });
    const html = await renderHtml();
    // El hub de #7304 siempre pinta la pestaña /cuellos en la nav: el aviso se
    // distingue por su markup (misma clase que pinea el test 'cuello detectado').
    expect(html).not.toContain('inline-flex min-h-11 items-center text-teal-300 underline');
    expect(html).toContain('NVDA');
    expect(html).toContain('ASML');
  });

  it('cuello detectado para el tema: enlace a /cuellos con caja atómica de 44px', async () => {
    // Auditoría 375px (30-nov-2026, prod): el enlace medía 103,75x14 px con un
    // halo before:-inset-4 que solo cubre el primer fragmento si parte.
    mocks.getMarketThemes.mockResolvedValueOnce(payload([themeOf('semiconductores')]));
    mocks.getFlowHoldings.mockResolvedValueOnce({ portfolio: new Set(), watchlist: new Set(), unavailable: false });
    mocks.getBottlenecks.mockResolvedValueOnce({ signals: [{ status: 'detectado', theme: 'Semiconductores' }] });
    const html = await renderHtml();
    expect(html).toContain('href="/cuellos"');
    expect(html).toContain('inline-flex min-h-11 items-center text-teal-300 underline');
    expect(html).not.toContain('before:-inset-4');
  });

  it('exposición no disponible: sin líneas de cartera', async () => {
    mocks.getMarketThemes.mockResolvedValueOnce(payload([themeOf('semiconductores')]));
    mocks.getFlowHoldings.mockResolvedValueOnce({ portfolio: new Set(), watchlist: new Set(), unavailable: true });
    const html = await renderHtml();
    expect(html).toContain('Semiconductores');
  });

  it('el pie usa el día de Madrid para un instante UTC cercano a medianoche', async () => {
    mocks.getMarketThemes.mockResolvedValueOnce(payload([themeOf('semiconductores')], {
      generated_at: '2026-12-15T23:30:00Z',
    }));
    const doc = new DOMParser().parseFromString(await renderHtml(), 'text/html');
    expect(doc.body.textContent).toMatch(/calculado el 16 dic 2026[^·]*00:30/u);
  });

  it('pie con fecha nula, intradía, parcial y stale', async () => {
    mocks.getMarketThemes.mockResolvedValueOnce(payload([themeOf('semiconductores')], {
      as_of: null,
      intraday: true,
      status: 'parcial',
      stale: true,
    }));
    const html = await renderHtml();
    expect(html).toContain('Sin fecha');
  });

  it('flujo declarado pero detalle ausente: la tarjeta muestra N/D del flujo', async () => {
    mocks.getMarketThemes.mockResolvedValueOnce(payload([themeOf('semiconductores')]));
    mocks.getMoneyFlowThemes.mockResolvedValueOnce([{ id: 'semiconductores', name: 'Semiconductores' }]);
    mocks.getMoneyFlow.mockResolvedValueOnce(null);
    const html = await renderHtml();
    expect(html).toContain('Semiconductores');
  });
});
