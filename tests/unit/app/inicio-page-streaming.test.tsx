import { Children, Suspense, isValidElement } from 'react';
import type { ReactElement, ReactNode } from 'react';
import { describe, expect, it, vi } from 'vitest';

// /inicio no debe esperar a los tickers de la cartera (todas las páginas de
// posiciones + watchlist) antes de devolver la página: solo los usan las
// noticias del final, que van en su propio <Suspense>.
const { tickerContext } = vi.hoisted(() => ({ tickerContext: vi.fn() }));
vi.mock('@/lib/actions/ticker-context.actions', () => ({ getTickerContext: tickerContext }));
vi.mock('next/server', () => ({ after: () => {} }));
vi.mock('next/headers', () => ({ cookies: async () => ({ get: () => undefined }) }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: async () => ({ id: 'u1' }) }));
vi.mock('@/lib/auth/sign-in-redirect', () => ({ redirectToSignIn: () => { throw new Error('redirect'); } }));
vi.mock('@/lib/i18n/server', () => ({ getT: async () => (key: string) => key }));
vi.mock('@/components/PersonalizedOverview', () => ({ default: (props: unknown) => props }));
vi.mock('@/components/market/HomeMarketStrip', () => ({ default: () => null }));
vi.mock('@/components/calendar/EarningsDayStrip', () => ({ default: () => null }));
const { followedEarnings } = vi.hoisted(() => ({ followedEarnings: vi.fn(async () => null) }));
vi.mock('@/lib/actions/catalysts.actions', () => ({ getFollowedEarnings: followedEarnings }));
vi.mock('@/components/NewsSection', () => ({ default: (props: { symbols?: string[] }) => props }));
vi.mock('@/components/LoadingState', () => ({ NewsLoadingSkeleton: () => null }));

describe('/inicio sin esperar a los tickers de la cartera', () => {
  it('devuelve la página aunque getTickerContext no haya respondido', async () => {
    tickerContext.mockReturnValue(new Promise(() => {}));
    const { default: Home } = await import('@/app/(root)/inicio/page');
    const page = await Promise.race([
      Home({ searchParams: Promise.resolve({ panel: '1' }) }),
      new Promise((resolve) => setTimeout(() => resolve('bloqueada'), 300)),
    ]);
    expect(page).not.toBe('bloqueada');
  });

  it('devuelve la página aunque la lectura de resultados seguidos no haya respondido (una sola, compartida)', async () => {
    tickerContext.mockResolvedValue({ portfolioTickers: [], watchlistTickers: [], availability: { portfolio: true, watchlist: true } });
    followedEarnings.mockClear();
    followedEarnings.mockReturnValue(new Promise(() => {}));
    const { default: Home } = await import('@/app/(root)/inicio/page');
    const page = await Promise.race([
      Home({ searchParams: Promise.resolve({ panel: '1' }) }),
      new Promise((resolve) => setTimeout(() => resolve('bloqueada'), 300)),
    ]);
    expect(page).not.toBe('bloqueada');
    expect(followedEarnings).toHaveBeenCalledTimes(1);
  });

  it('monta el contexto de mercado (HomeMarketStrip) en su propio Suspense', async () => {
    tickerContext.mockResolvedValue({ portfolioTickers: [], watchlistTickers: [], availability: { portfolio: true, watchlist: true } });
    const { default: Home } = await import('@/app/(root)/inicio/page');
    const { default: Strip } = await import('@/components/market/HomeMarketStrip');
    const page = (await Home({ searchParams: Promise.resolve({ panel: '1' }) })) as ReactElement<{ children?: ReactNode }>;
    // La tira va en el slot afterToday del resumen (tras «Qué ha cambiado»),
    // en su propio Suspense.
    const overview = Children.toArray(page.props.children).find(
      (child) => isValidElement(child) && (child.props as { afterToday?: ReactNode }).afterToday !== undefined,
    ) as ReactElement<{ afterToday?: ReactNode }> | undefined;
    const slot = overview?.props.afterToday;
    const mounted = isValidElement(slot) && slot.type === Suspense
      && isValidElement((slot.props as { children?: ReactNode }).children)
      && ((slot.props as { children: ReactElement }).children).type === Strip;
    expect(mounted).toBe(true);
  });

  it('las noticias siguen pidiéndose con los tickers de la cartera (o generales sin cartera)', async () => {
    const { PortfolioNews } = await import('@/app/(root)/inicio/PortfolioNews');
    tickerContext.mockResolvedValueOnce({ portfolioTickers: ['KO', 'MSFT'], watchlistTickers: [], availability: { portfolio: true, watchlist: true } });
    expect(((await PortfolioNews()) as { props: { symbols?: string[] } }).props.symbols).toEqual(['KO', 'MSFT']);
    tickerContext.mockResolvedValueOnce({ portfolioTickers: [], watchlistTickers: ['AAPL'], availability: { portfolio: true, watchlist: true } });
    expect(((await PortfolioNews()) as { props: { symbols?: string[] } }).props.symbols).toBeUndefined();
    tickerContext.mockRejectedValueOnce(new Error('backend caído'));
    expect(((await PortfolioNews()) as { props: { symbols?: string[] } }).props.symbols).toBeUndefined();
  });
});
