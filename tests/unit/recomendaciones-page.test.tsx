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
vi.mock('@/lib/actions/ticker-context.actions', () => ({
  getTickerContext: async () => ({
    portfolioTickers: h.portfolioTickers,
    watchlistTickers: h.watchlistTickers,
    availability: { portfolio: true, watchlist: true },
  }),
}));
vi.mock('@/lib/actions/recommendations.actions', () => ({
  getRecommendations: async (tickers: string[]) => ({
    items: {},
    missing: tickers,
    unavailable: false,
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
});

describe('aviso de universo truncado al tope de 60', () => {
  it('con 61 empresas avisa «Se muestran 60 de 61» sin mezclarlo con fuentes caídas', async () => {
    h.portfolioTickers = Array.from({ length: 61 }, (_, i) => `T${String(i).padStart(2, '0')}`);
    render(await RecomendacionesPage());
    const notice = screen.getByTestId('recommendations-truncated');
    expect(squash(notice.textContent ?? '')).toContain('Se muestran 60 de 61 empresas');
    expect(screen.queryByText(/La lista puede estar incompleta/)).toBeNull();
  });

  it('con 60 o menos no aparece', async () => {
    h.portfolioTickers = ['AAA', 'BBB'];
    render(await RecomendacionesPage());
    expect(screen.queryByTestId('recommendations-truncated')).toBeNull();
  });

  it('en inglés: «Showing 60 of 61 companies»', async () => {
    h.locale = 'en';
    h.portfolioTickers = Array.from({ length: 61 }, (_, i) => `T${String(i).padStart(2, '0')}`);
    render(await RecomendacionesPage());
    expect(squash(screen.getByTestId('recommendations-truncated').textContent ?? '')).toContain('Showing 60 of 61 companies');
  });
});

describe('estado vacío (A14)', () => {
  it('sin cartera ni watchlist enlaza a «Cartera» (no «Resumen») y a Watchlist', async () => {
    render(await RecomendacionesPage());
    expect(screen.getByRole('link', { name: 'Cartera' })).toHaveAttribute('href', '/portfolio');
    expect(screen.queryByRole('link', { name: 'Resumen' })).toBeNull();
    expect(screen.getByRole('link', { name: 'Watchlist' })).toHaveAttribute('href', '/watchlist');
    const info = screen.getByRole('button', { name: /Más información: Recomendaciones/ });
    expect(info).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(info);
    expect(info).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByRole('link', { name: 'ProPicks' })).toHaveAttribute('href', '/propicks');
  });
});
