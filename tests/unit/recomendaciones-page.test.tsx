/** Página /recomendaciones: el universo truncado al tope de 60 de la API por
 * lotes se declara en pantalla, y es un aviso DISTINTO del de fuentes
 * caídas (universeIncomplete). Fixtures sintéticos; el ranking se sustituye
 * por un stub porque jsdom no renderiza server components asíncronos
 * anidados (patrón de tests/unit/taxes/tax-page.test.tsx); las filas se
 * fijan en recommendations-ranking.test.tsx. */
import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const h = vi.hoisted(() => ({
  locale: 'es' as 'es' | 'en',
  portfolioTickers: [] as string[],
  watchlistTickers: [] as string[],
  items: {} as Record<string, unknown>,
  unavailable: false,
  pending: false,
  partial: false,
  stale: false,
  asOf: null as string | null,
  contextThrows: false,
  availability: { portfolio: true, watchlist: true },
}));

vi.mock('@/lib/i18n/server', async () => {
  const { createTranslator } = await import('@/lib/i18n/translate');
  const { createFormatters } = await import('@/lib/format');
  return {
    getT: async () => createTranslator(h.locale),
    getFormat: async () => createFormatters(h.locale),
  };
});
vi.mock('@/lib/i18n/metadata', () => ({ i18nPageMetadata: vi.fn() }));
vi.mock('@/lib/auth/require-user', () => ({
  requireAuthenticatedUser: async () => ({ id: 'test-user' }),
}));
vi.mock('@/lib/actions/ticker-context.actions', () => ({
  getTickerContext: async () => {
    if (h.contextThrows) throw new Error('motor caído');
    return {
      portfolioTickers: h.portfolioTickers,
      watchlistTickers: h.watchlistTickers,
      availability: h.availability,
    };
  },
}));
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: vi.fn() }) }));
vi.mock('@/lib/actions/recommendations.actions', () => ({
  getRecommendations: async (tickers: string[]) => ({
    items: h.items,
    missing: tickers.filter((ticker) => !(ticker in h.items)),
    unavailable: h.unavailable,
    pending: h.pending,
    partial: h.partial,
    stale: h.stale,
    asOf: h.asOf,
    computed: Object.keys(h.items).length,
    total: tickers.length,
  }),
  getRecommendationsHistory: async () => ({ history: null, unavailable: true }),
}));
vi.mock('@/components/research/RecommendationsRanking', () => ({
  RecommendationsRanking: () => <div data-testid="ranking-stub" />,
}));
vi.mock('@/components/research/RecommendationsHistoryPanel', () => ({
  RecommendationsHistoryPanel: () => <div data-testid="history-stub" />,
}));

import RecomendacionesPage from '@/app/(root)/recomendaciones/page';

const squash = (s: string) => s.replace(/[\s  ]+/g, ' ');

beforeEach(() => {
  h.locale = 'es';
  h.portfolioTickers = [];
  h.watchlistTickers = [];
  h.items = {};
  h.unavailable = false;
  h.pending = false;
  h.partial = false;
  h.stale = false;
  h.asOf = null;
  h.contextThrows = false;
  h.availability = { portfolio: true, watchlist: true };
});

describe('aviso de universo truncado al tope de 60', () => {
  it('con 61 empresas avisa «Se muestran 60 de 61» sin mezclarlo con fuentes caídas', async () => {
    h.portfolioTickers = Array.from({ length: 61 }, (_, i) => `T${String(i).padStart(2, '0')}`);
    render(await RecomendacionesPage());
    const notice = await screen.findByTestId('recommendations-truncated');
    expect(squash(notice.textContent ?? '')).toContain('Se muestran 60 de 61 empresas');
    expect(screen.queryByText(/La lista puede estar incompleta/)).toBeNull();
  });

  it('con 60 o menos no aparece', async () => {
    h.portfolioTickers = ['AAA', 'BBB'];
    render(await RecomendacionesPage());
    await screen.findByTestId('recommendations-universe-counts');
    expect(screen.queryByTestId('recommendations-truncated')).toBeNull();
  });

  it('en inglés: «Showing 60 of 61 companies»', async () => {
    h.locale = 'en';
    h.portfolioTickers = Array.from({ length: 61 }, (_, i) => `T${String(i).padStart(2, '0')}`);
    render(await RecomendacionesPage());
    expect(squash((await screen.findByTestId('recommendations-truncated')).textContent ?? '')).toContain('Showing 60 of 61 companies');
  });
});

describe('estado vacío (A14)', () => {
  it('sin cartera ni watchlist enlaza a «Cartera» (no «Resumen») y a Watchlist', async () => {
    render(await RecomendacionesPage());
    expect(await screen.findByRole('link', { name: 'Cartera' })).toHaveAttribute('href', '/portfolio');
    expect(screen.queryByRole('link', { name: 'Resumen' })).toBeNull();
    expect(screen.getByRole('link', { name: 'Watchlist' })).toHaveAttribute('href', '/watchlist');
    const info = screen.getByRole('button', { name: /Más información: Recomendaciones/ });
    expect(info).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(info);
    expect(info).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByRole('link', { name: 'ProPicks' })).toHaveAttribute('href', '/propicks');
  });
});

describe('cero explicado (auditoría 4f)', () => {
  const rec = (ticker: string, fair: Record<string, unknown>, extra: Record<string, unknown> = {}) => ({
    ticker, verdict: 'vigilar', verdict_label: 'Vigilar', score: 65, score_max: 100,
    confidence: 0.8,
    score_components: { valoracion: 0, tesis: 10, analistas: 10, screener: 10, catalizadores: 10, noticias: 5, insider: 5, institucional: 5, dca: 5, cartera: 5 },
    confidence_blocks_present: ['fair_value', 'price', 'thesis', 'analysts', 'screener', 'catalysts', 'news', 'insider_13f'], confidence_blocks_total: 10,
    confidence_cap: null, confidence_cap_reason: null, upside_pct: null,
    fair_value: { value: 266, currency: 'EUR', source: 'motor', rule: 'motor_orientativo',
      stale: false, publishable: false, as_of: null, thesis_version: null, reason: null,
      plausible: true, ...fair },
    price: 100, what: 'x', why: [], risks: [], invalidators: [], sources: [],
    missing_data: [], disabled_sources: [], disclaimer: 'Not financial advice.', language: 'es',
    ...extra,
  });

  it('0 para estudiar pinta el embudo por filtro', async () => {
    h.portfolioTickers = ['ORIE', 'STAL', 'LOWU'];
    h.items = {
      ORIE: rec('ORIE', {}),
      STAL: rec('STAL', { publishable: true, stale: true }),
      LOWU: rec('LOWU', { publishable: true }, { upside_pct: 0.1, score: 90, confidence: 0.9 }),
    };
    render(await RecomendacionesPage());
    const funnel = await screen.findByTestId('recommendations-funnel-zero');
    expect(squash(funnel.textContent ?? '')).toContain(
      '3 evaluadas → 2 con valor publicable → 1 vigente → 1 plausible → 0 con potencial',
    );
  });

  it('sin respuesta del motor: conteos del universo y reintento, no un cero mudo', async () => {
    h.portfolioTickers = ['AAA'];
    h.watchlistTickers = ['BBB', 'CCC'];
    h.unavailable = true;
    render(await RecomendacionesPage());
    const box = await screen.findByTestId('recommendations-unavailable');
    expect(squash(box.textContent ?? '')).toContain('1 en cartera · 2 en watchlist · 3 únicas · 3 consultadas · 0 con recomendación');
    expect(screen.getByRole('button', { name: /Reintentar/ })).toBeTruthy();
  });
});

describe('carga sin atasco', () => {
  it('si la lectura del universo falla, error visible con reintento, no esqueleto eterno', async () => {
    h.contextThrows = true;
    render(await RecomendacionesPage());
    const box = await screen.findByTestId('recommendations-unavailable');
    expect(squash(box.textContent ?? '')).toContain('no responde');
    expect(screen.getByRole('button', { name: /Reintentar/ })).toBeTruthy();
    expect(screen.queryByTestId('recommendations-loading')).toBeNull();
  });
});

describe('vacío honesto y conteos (auditoría 15-dic)', () => {
  const rec = (ticker: string) => ({
    ticker, verdict: 'vigilar', verdict_label: 'Vigilar', score: 65, score_max: 100,
    confidence: 0.8,
    score_components: { valoracion: 0, tesis: 10, analistas: 10, screener: 10, catalizadores: 10, noticias: 5, insider: 5, institucional: 5, dca: 5, cartera: 5 },
    confidence_blocks_present: ['fair_value', 'price', 'thesis', 'analysts', 'screener', 'catalysts', 'news', 'insider_13f'], confidence_blocks_total: 10,
    confidence_cap: null, confidence_cap_reason: null, upside_pct: null,
    fair_value: null, price: 100, what: 'x', why: [], risks: [], invalidators: [],
    sources: [], missing_data: [], disabled_sources: [], disclaimer: 'x', language: 'es',
  });

  it('si cartera/watchlist no se pudieron leer, no dice «no sigues empresas»', async () => {
    h.availability = { portfolio: false, watchlist: false };
    render(await RecomendacionesPage());
    expect(await screen.findByText(/No se pudo leer tu cartera o tu watchlist/)).toBeInTheDocument();
    expect(screen.queryByText(/Aún no sigues ninguna empresa/)).toBeNull();
  });

  it('sigue empresas pero el motor no las conoce: vacío sin culpar al usuario', async () => {
    h.portfolioTickers = ['AAA', 'BBB'];
    h.items = {};
    render(await RecomendacionesPage());
    expect(await screen.findByText(/Sigues empresas, pero ninguna tiene recomendación/)).toBeInTheDocument();
    expect(screen.queryByText(/Aún no sigues ninguna empresa/)).toBeNull();
  });

  it('57 consultadas y 55 con recomendación se explican en la vista con ranking', async () => {
    h.portfolioTickers = Array.from({ length: 57 }, (_, i) => `T${String(i).padStart(2, '0')}`);
    h.items = Object.fromEntries(h.portfolioTickers.slice(0, 55).map((t) => [t, rec(t)]));
    render(await RecomendacionesPage());
    const counts = await screen.findByTestId('recommendations-universe-counts');
    expect(squash(counts.textContent ?? '')).toContain('57 consultadas · 55 con recomendación · 2 sin empresa en el motor');
    expect(screen.getByText(/Sin recomendación para T55, T56/)).toBeInTheDocument();
  });
});

describe('extremos r62: duplicados y extras no inflan conteos', () => {
  const rec = (ticker: string) => ({
    ticker, verdict: 'vigilar', verdict_label: 'Vigilar', score: 65, score_max: 100,
    confidence: 0.8,
    score_components: { valoracion: 0, tesis: 10, analistas: 10, screener: 10, catalizadores: 10, noticias: 5, insider: 5, institucional: 5, dca: 5, cartera: 5 },
    confidence_blocks_present: ['fair_value', 'price', 'thesis', 'analysts', 'screener', 'catalysts', 'news', 'insider_13f'], confidence_blocks_total: 10,
    confidence_cap: null, confidence_cap_reason: null, upside_pct: null,
    fair_value: null, price: 100, what: 'x', why: [], risks: [], invalidators: [],
    sources: [], missing_data: [], disabled_sources: [], disclaimer: 'x', language: 'es',
  });
  it('aapl/AAPL es una empresa y un ticker no pedido no cuenta', async () => {
    h.portfolioTickers = ['aapl', 'AAPL'];
    h.watchlistTickers = ['Aapl', 'MSFT'];
    h.items = { AAPL: rec('AAPL'), EXTRA: rec('EXTRA') };
    render(await RecomendacionesPage());
    const counts = await screen.findByTestId('recommendations-universe-counts');
    expect(squash(counts.textContent ?? '')).toContain(
      '1 en cartera · 2 en watchlist · 2 únicas · 2 consultadas · 1 con recomendación · 1 sin empresa en el motor',
    );
    expect(screen.getByText(/Sin recomendación para MSFT/)).toBeInTheDocument();
  });
});

describe('frío no bloqueante: pending y parcial útil', () => {
  const rec = (ticker: string) => ({
    ticker, verdict: 'vigilar', verdict_label: 'Vigilar', score: 65, score_max: 100,
    confidence: 0.8,
    score_components: { valoracion: 0, tesis: 10, analistas: 10, screener: 10, catalizadores: 10, noticias: 5, insider: 5, institucional: 5, dca: 5, cartera: 5 },
    confidence_blocks_present: ['fair_value', 'price', 'thesis', 'analysts', 'screener', 'catalysts', 'news', 'insider_13f'], confidence_blocks_total: 10,
    confidence_cap: null, confidence_cap_reason: null, upside_pct: null,
    fair_value: null, price: 100, what: 'x', why: [], risks: [], invalidators: [],
    sources: [], missing_data: [], disabled_sources: [], disclaimer: 'x', language: 'es',
  });

  it('primera pasada en frío: «preparando», nunca «el motor no responde»', async () => {
    h.portfolioTickers = ['AAA', 'BBB'];
    h.pending = true;
    h.items = {};
    render(await RecomendacionesPage());
    const box = await screen.findByTestId('recommendations-preparing');
    expect(squash(box.textContent ?? '')).toContain('Preparando tus recomendaciones');
    expect(screen.queryByTestId('recommendations-unavailable')).toBeNull();
  });

  it('parcial útil: ranking con avance declarado mientras completa', async () => {
    h.portfolioTickers = ['AAA', 'BBB', 'CCC'];
    h.pending = true;
    h.partial = true;
    h.items = { AAA: rec('AAA') };
    render(await RecomendacionesPage());
    const box = await screen.findByTestId('recommendations-partial');
    expect(squash(box.textContent ?? '')).toContain('Avance parcial: 1 de 3 empresas puntuadas');
    expect(screen.getByTestId('ranking-stub')).toBeTruthy();
  });

  it('copia completa fechada declara su fecha mientras refresca', async () => {
    h.portfolioTickers = ['AAA'];
    h.stale = true;
    h.asOf = '2026-12-14T10:00:00+00:00';
    h.items = { AAA: rec('AAA') };
    render(await RecomendacionesPage());
    const box = await screen.findByTestId('recommendations-stale-batch');
    expect(squash(box.textContent ?? '')).toContain('Ranking calculado el 2026-12-14');
  });
});
