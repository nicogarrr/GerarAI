import { render, screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

// Server component asincrono: getT/getFormat leen la cookie de locale.
const cookie = vi.hoisted(() => ({ locale: undefined as string | undefined }));
vi.mock('next/headers', () => ({
  cookies: async () => ({
    get: (name: string) => (name === 'gerarai_locale' && cookie.locale ? { value: cookie.locale } : undefined),
  }),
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

import { DividendSnapshotWithKeyStats } from '@/components/research/DividendSnapshotWithKeyStats';
import type { CompanyDividends } from '@/lib/research/dividends';
import type { KeyStats } from '@/lib/research/key-stats';

const keyStats: KeyStats = {
  symbol: 'TEST',
  fetched_at: 0,
  currency: 'USD',
  dividend_yield: 0.0234,
  payout_ratio: 0.45,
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
  const element = await DividendSnapshotWithKeyStats({ currency: 'USD', dividends, keyStatsPromise });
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
    const usage = page.match(/<DividendSnapshotWithKeyStats[\s\S]*?\/>/);
    expect(usage).not.toBeNull();
    expect((usage as RegExpMatchArray)[0]).toMatch(/keyStatsPromise=\{overviewKeyStatsPromise \?\? Promise\.resolve\(null\)\}/);
    expect(page).not.toMatch(/<DividendSnapshotPanel[^>]*keyStats=\{null\}/);
    expect(page).not.toMatch(/<DividendSnapshotPanel[\s\S]{0,200}?keyStats=\{null\}/);
  });

  it('el esqueleto reserva la altura del panel en móvil (≈1060 px a 375 px) para evitar salto de layout', () => {
    const fallback = page.match(/<Suspense fallback=\{<div className="([^"]*)"[^\n]*>\s*<DividendSnapshotWithKeyStats/);
    expect(fallback).not.toBeNull();
    const tokens = (fallback as RegExpMatchArray)[1].split(/\s+/);
    expect(tokens).toContain('h-[66rem]');
    expect(tokens).toContain('md:h-48');
    expect(tokens).not.toContain('h-48');
  });

  it('el wrapper va en su propio Suspense', () => {
    expect(page).toMatch(/<Suspense fallback=\{[^\n]*\}>\s*<DividendSnapshotWithKeyStats/);
  });
});
