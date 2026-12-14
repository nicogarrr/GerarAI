import { render, screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

// Server component asincrono: getT/getFormat leen la cookie de locale.
const cookie = vi.hoisted(() => ({ locale: undefined as string | undefined }));
vi.mock('next/headers', () => ({
  cookies: async () => ({
    get: (name: string) => (name === 'gerarai_locale' && cookie.locale ? { value: cookie.locale } : undefined),
  }),
  headers: async () => new Headers(),
}));

// jsdom no implementa matchMedia y Panel lo usa (useMediaQuery).
if (typeof window !== 'undefined' && typeof window.matchMedia !== 'function') {
  window.matchMedia = ((query: string) => ({
    matches: false,
    media: query,
    onchange: null,
    addEventListener() {},
    removeEventListener() {},
    addListener() {},
    removeListener() {},
    dispatchEvent: () => false,
  })) as unknown as typeof window.matchMedia;
}

import { DividendSnapshotWithKeyStats, dividendSkeletonHeightPx, DIVIDEND_SKELETON_CLASS } from '@/components/research/DividendSnapshotWithKeyStats';
import type { CompanyDividends } from '@/lib/research/dividends';
import type { KeyStats } from '@/lib/research/key-stats';
import type { ResearchTtm } from '@/lib/research/ttm-display';
import type { ExtendedQuote } from '@/lib/market/extended-quote';

// Yield derivado 1,20/51,28 = 2,34 % y payout canónico 1,20/2,6667 = 45,0 %:
// sin cotización ni TTM serían N/D (nunca los ratios de Yahoo, A11/A15).
const quote = { price: 51.28, currency: 'USD', status: 'ok' } as unknown as ExtendedQuote;
const ttm: ResearchTtm = { ticker: 'TEST', as_of: '2026-11-30', formula: 'TTM', metrics: [{ metric: 'eps_diluted', value: 2.6667, unit: 'USD/shares', basis: 'TTM', label: 'BPA diluido', provenance: 'OFICIAL', period_end: '2026-09-30' }] };

const keyStats: KeyStats = {
  symbol: 'TEST',
  adr_ratio_unknown: false,
  fetched_at: 0,
  currency: 'USD',
  provider_dividend_yield: 0.0234,
  provider_payout_ratio: 0.45,
  dividend_rate: 1.2,
  ex_dividend: { date: '2026-12-10', upcoming: true, source: 'Yahoo Finance (no oficial)' },
};

const dividends: CompanyDividends = {
  ticker: 'TEST',
  company_name: 'Test Co',
  as_of: '2026-11-30',
  desde: '2021-12-01',
  hasta: '2026-11-30',
  count: 2,
  records: [
    { ex_date: '2026-11-20', pay_date: '2026-12-05', amount: 0.25, currency: 'USD', source: 'fmp' },
    { ex_date: '2026-08-20', pay_date: null, amount: 0.2, currency: 'USD', source: 'yahoo_finance' },
  ],
  uncertain: [],
  frequency_per_year: 4,
  frequency_basis: 'trailing_12m',
  last_fetched_at: '2026-11-20T12:00:00',
};

import type React from 'react';
import { readFileSync } from 'node:fs';

// El wrapper devuelve <DividendSnapshotPanel keyStats=…/>: se resuelve esa capa a mano
// (jsdom no renderiza server components asíncronos anidados) y se pinta el resultado.
const show = async (keyStatsPromise: Promise<KeyStats | null>) => {
  const element = await DividendSnapshotWithKeyStats({ currency: 'USD', dividends, keyStatsPromise, quotePromise: Promise.resolve(quote), ttmPromise: Promise.resolve(ttm) });
  const panel = element as unknown as { type: (props: unknown) => Promise<React.ReactElement>; props: unknown };
  return render(await panel.type(panel.props));
};

beforeEach(() => {
  cookie.locale = undefined;
});

describe('DividendSnapshotWithKeyStats (resumen de la ficha)', () => {
  it('con key-stats no nulos pinta yield, payout, dividendo anual y ex-dividendo, no N/D', async () => {
    await show(Promise.resolve(keyStats));
    expect(screen.getByText(/2,34\s*%/)).toBeVisible();
    expect(screen.getByText(/45,0\s*%/)).toBeVisible();
    expect(screen.getByText('1,20 US$')).toBeVisible();
    expect(screen.getByText('10 dic 2026')).toBeVisible();
  });

  it('el histórico de dividendos llega al panel: filas con fecha ex e importe, no el error de carga', async () => {
    await show(Promise.resolve(keyStats));
    const table = screen.getByRole('table');
    expect(within(table).getByRole('rowheader', { name: /20 nov 2026/ })).toBeVisible();
    expect(within(table).getByRole('rowheader', { name: /20 ago 2026/ })).toBeVisible();
    expect(within(table).getByText('0,25')).toBeVisible();
    expect(within(table).getByText('0,20')).toBeVisible();
    expect(screen.queryByRole('status')).toBeNull();
  });

  it('si los key-stats no llegan (null) el panel declara N/D con su motivo y no inventa cifras', async () => {
    await show(Promise.resolve(null));
    expect(screen.queryByText(/2,34\s*%/)).toBeNull();
    expect(screen.getAllByText('N/D').length).toBeGreaterThanOrEqual(3);
  });
});

describe('ficha: el resumen entrega los key-stats al panel de dividendos', () => {
  const page = readFileSync('app/(root)/research/[ticker]/page.tsx', 'utf8');

  it('el overview usa el wrapper con la promesa compartida y no pasa keyStats={null}', () => {
    const usage = [...page.matchAll(/<DividendSnapshotWithKeyStats[\s\S]*?\/>/g)].find(([tag]) => tag.includes('overviewKeyStatsPromise'));
    expect(usage).toBeDefined();
    expect((usage as RegExpMatchArray)[0]).toMatch(/keyStatsPromise=\{overviewKeyStatsPromise \?\? Promise\.resolve\(null\)\}/);
    expect(page).not.toMatch(/<DividendSnapshotPanel[^>]*keyStats=\{null\}/);
    expect(page).not.toMatch(/<DividendSnapshotPanel[\s\S]{0,200}?keyStats=\{null\}/);
  });

  it('el esqueleto de la página usa la altura medida por histórico (variable CSS), no una fija', () => {
    expect(page).toMatch(
      /<Suspense fallback=\{<div className=\{`\$\{DIVIDEND_SKELETON_CLASS\} animate-pulse[^`]*`\} style=\{\{ '--dividend-skeleton-h': `\$\{dividendSkeletonHeightPx\(glanceDividends\)\}px` \} as CSSProperties\} \/>\}>\s*<DividendSnapshotWithKeyStats/,
    );
  });

  it('la clase del esqueleto lee la variable en móvil y vuelve a h-48 desde md', () => {
    expect(DIVIDEND_SKELETON_CLASS.split(' ')).toEqual(['h-[var(--dividend-skeleton-h)]', 'md:h-48']);
  });

  it('el wrapper va en su propio Suspense', () => {
    expect(page).toMatch(/<Suspense fallback=\{[^\n]*\}>\s*<DividendSnapshotWithKeyStats/);
  });
});

describe('dividendSkeletonHeightPx: altura del esqueleto por rama (medida a 375 px)', () => {
  const d = (n: number): CompanyDividends => ({ ...dividends, count: n, records: [] });

  it('null: 802 px (798 medido + 4)', () => {
    expect(dividendSkeletonHeightPx(null)).toBe(802);
  });
  it('sin histórico (count 0): 878 px (874 medido + 4)', () => {
    expect(dividendSkeletonHeightPx(d(0))).toBe(878);
  });
  it('1 a 6 filas: 802 + 37 por fila', () => {
    expect(dividendSkeletonHeightPx(d(1))).toBe(839);
    expect(dividendSkeletonHeightPx(d(3))).toBe(913);
    expect(dividendSkeletonHeightPx(d(6))).toBe(1024);
  });
  it('7 filas 1061 y tabla llena topa en 1088', () => {
    expect(dividendSkeletonHeightPx(d(7))).toBe(1061);
    expect(dividendSkeletonHeightPx(d(8))).toBe(1088);
    expect(dividendSkeletonHeightPx(d(50))).toBe(1088);
  });
});
