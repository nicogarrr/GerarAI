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

import { DividendSnapshotPanel } from '@/components/research/DividendSnapshotPanel';
import type { CompanyDividends } from '@/lib/research/dividends';
import type { KeyStats } from '@/lib/research/key-stats';
import type { ResearchTtm } from '@/lib/research/ttm-display';

// BPA TTM canónico: payout = DPS 1,20 / 2,6667 = 45,0 % (el provider_payout_ratio
// de Yahoo del fixture vale lo mismo a propósito: si el panel volviera a
// pintar el de Yahoo, el caso sin TTM de abajo lo delataría).
const ttm: ResearchTtm = {
  ticker: 'TEST', as_of: '2026-11-30', formula: 'TTM',
  metrics: [{ metric: 'eps_diluted', value: 2.6667, unit: 'USD/shares', basis: 'TTM', label: 'BPA diluido', provenance: 'OFICIAL', period_end: '2026-09-30' }],
};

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

const show = async (over: Partial<{ keyStats: KeyStats | null; dividends: CompanyDividends | null; ttm: ResearchTtm | null; livePrice: number | null; liveCurrency: string | null }> = {}) =>
  render(
    await DividendSnapshotPanel({
      currency: 'USD',
      keyStats: over.keyStats === undefined ? keyStats : over.keyStats,
      dividends: over.dividends === undefined ? dividends : over.dividends,
      ttm: over.ttm === undefined ? ttm : over.ttm,
      // Precio vivo por defecto: yield derivado 1,20 / 51,28 = 2,34 %.
      livePrice: over.livePrice === undefined ? 51.28 : over.livePrice,
      liveCurrency: over.liveCurrency === undefined ? 'USD' : over.liveCurrency,
    }),
  );

beforeEach(() => {
  cookie.locale = undefined;
});

describe('DividendSnapshotPanel', () => {
  it('pinta yield, payout, dividendo anual, ex-dividendo y frecuencia con el historial', async () => {
    await show();

    expect(screen.getByRole('heading', { name: 'Dividendos' })).toBeVisible();
    expect(screen.getByText('Rentabilidad por dividendo')).toBeVisible();
    expect(screen.getByText(/2,34\s*%/)).toBeVisible();
    expect(screen.getByText('Payout')).toBeVisible();
    expect(screen.getByText(/45,0\s*%/)).toBeVisible();
    expect(screen.getByText('Dividendo anual por acción')).toBeVisible();
    expect(screen.getByText('1,20 US$')).toBeVisible();
    expect(screen.getByText('Próximo ex-dividendo')).toBeVisible();
    expect(screen.getByText('10 dic 2026')).toBeVisible();
    expect(screen.getByText('Frecuencia')).toBeVisible();
    expect(screen.getByText('Trimestral (4 pagos en 12 meses)')).toBeVisible();
    expect(screen.getByText('Estimado del historial guardado')).toBeVisible();

    expect(screen.getByRole('columnheader', { name: 'Fecha ex' })).toBeVisible();
    expect(screen.getByRole('columnheader', { name: 'Importe' })).toBeVisible();
    expect(screen.getByRole('columnheader', { name: 'Divisa' })).toBeVisible();
    expect(screen.getByRole('columnheader', { name: 'Fuente' })).toBeVisible();
    expect(screen.getByText('20 nov 2026')).toBeVisible();
    expect(screen.getByText('Pago: 5 dic 2026')).toBeVisible();
    expect(screen.getByText('0,25')).toBeVisible();
    expect(screen.getByText('FMP (no oficial)')).toBeVisible();
    expect(screen.getAllByText('Yahoo Finance (no oficial)').length).toBeGreaterThan(0);
    expect(screen.getByText(/no se descuentan retenciones/)).toBeVisible();

    const linkTokens = (screen.getByRole('link', { name: 'Calendario de dividendos' }).getAttribute('class') ?? '').split(/\s+/);
    expect(linkTokens).toContain('min-h-11');
    expect(linkTokens).toContain('sm:min-h-0');
  });

  it('yield derivado del precio vivo; sin precio en la misma divisa es N/D, nunca el ratio de Yahoo (A11/A15)', async () => {
    const view = render(await DividendSnapshotPanel({ currency: 'EUR', keyStats, dividends, livePrice: 100, liveCurrency: 'USD' }));
    const yieldStat = () => screen.getByText('Rentabilidad por dividendo').parentElement!;
    expect(within(yieldStat()).getByText(/1,20\s*%/)).toBeVisible();
    expect(within(yieldStat()).queryByText(/Yahoo Finance/)).toBeNull();
    view.rerender(await DividendSnapshotPanel({ currency: 'USD', keyStats, dividends, livePrice: 100, liveCurrency: 'EUR' }));
    expect(within(yieldStat()).getByText('N/D')).toBeVisible();
    expect(within(yieldStat()).queryByText(/2,34\s*%/)).toBeNull();
    view.rerender(await DividendSnapshotPanel({ currency: 'USD', keyStats: { ...keyStats, currency: null, provider_dividend_yield: null }, dividends, livePrice: 100, liveCurrency: 'USD' }));
    expect(within(yieldStat()).getByText('N/D')).toBeVisible();
    expect(screen.queryByText('1,20 US$')).toBeNull();
  });

  it('sin historial guardado pinta N/D con motivo y no inventa pagos', async () => {
    await show({
      dividends: {
        ...dividends,
        count: 0,
        records: [],
        frequency_per_year: null,
        frequency_basis: 'no_records',
        last_fetched_at: null,
      },
    });

    expect(screen.getByText('N/D: sin pagos registrados.')).toBeVisible();
    expect(screen.getByText(/No hay dividendos guardados para esta empresa/)).toBeVisible();
    expect(screen.queryByRole('table')).toBeNull();
  });

  it('si falla la lectura del historial lo dice y mantiene las cifras de la ficha', async () => {
    await show({ dividends: null });

    expect(screen.getByText(/No se pudo cargar el historial de dividendos/)).toBeVisible();
    expect(screen.getByText(/2,34\s*%/)).toBeVisible();
    expect(screen.queryByRole('table')).toBeNull();
  });

  it('frecuencia con cobertura insuficiente se declara N/D, no se inventa', async () => {
    await show({
      dividends: { ...dividends, frequency_basis: 'insufficient_coverage', frequency_per_year: null },
    });

    expect(screen.getByText('N/D: el historial guardado no cubre 12 meses.')).toBeVisible();
  });

  it('cero pagos en 12 meses se dice con palabras; una fuente desconocida se pinta cruda', async () => {
    await show({
      dividends: {
        ...dividends,
        frequency_basis: 'trailing_12m',
        frequency_per_year: 0,
        records: [{ ex_date: '2026-11-20', pay_date: null, amount: 0.25, currency: 'USD', source: 'otra_fuente' }],
      },
    });

    expect(screen.getByText('Sin pagos en 12 meses')).toBeVisible();
    expect(screen.getByText('otra_fuente')).toBeVisible();
  });

  it('frecuencia no inferida se declara N/D, nunca cero pagos ni frecuencia inventada', async () => {
    await show({
      dividends: { ...dividends, frequency_basis: 'trailing_12m', frequency_per_year: null },
    });

    // Veracidad: ausente = N/D. Un ?? 0 pintaria 'Sin pagos en 12 meses' con la tabla
    // llena debajo; un ?? 4 pintaria 'Trimestral'. Ambos mienten.
    expect(screen.getByText('N/D: frecuencia no inferida del historial.')).toBeVisible();
    expect(screen.queryByText('Sin pagos en 12 meses')).toBeNull();
    expect(screen.queryByText(/Trimestral/)).toBeNull();
    expect(screen.getByRole('table')).toBeVisible();
  });

  it('en inglés la frecuencia no inferida también se declara N/D', async () => {
    cookie.locale = 'en';
    await show({
      dividends: { ...dividends, frequency_basis: 'trailing_12m', frequency_per_year: null },
    });

    expect(screen.getByText('N/A: frequency not inferred from the history.')).toBeVisible();
    expect(screen.queryByText('No payments in 12 months')).toBeNull();
  });

  it('la fuente yahoo_finance se etiqueta en la fila de la tabla, no en crudo', async () => {
    await show({
      keyStats: { ...keyStats, ex_dividend: null },
      dividends: {
        ...dividends,
        records: [{ ex_date: '2026-11-20', pay_date: null, amount: 0.25, currency: 'USD', source: 'yahoo_finance' }],
      },
    });

    const table = screen.getByRole('table');
    expect(within(table).getByText('Yahoo Finance (no oficial)')).toBeVisible();
    expect(within(table).queryByText('yahoo_finance')).toBeNull();
  });

  it('payout canónico DPS/BPA TTM como en Vistazo; sin TTM es N/D, nunca el provider_payout_ratio de Yahoo (A15)', async () => {
    const view = await show();
    const payoutStat = () => screen.getByText('Payout').parentElement!;
    expect(within(payoutStat()).getByText(/45,0\s*%/)).toBeVisible();
    view.rerender(await DividendSnapshotPanel({ currency: 'USD', keyStats, dividends, livePrice: 51.28, liveCurrency: 'USD', ttm: null }));
    expect(within(payoutStat()).getByText('N/D')).toBeVisible();
    expect(within(payoutStat()).queryByText(/45,0\s*%/)).toBeNull();
  });

  it('sin datos de mercado pinta N/D con motivo, sin ceros fabricados', async () => {
    await show({ keyStats: null });

    expect(screen.getByText('Rentabilidad por dividendo')).toBeVisible();
    expect(screen.getAllByText('N/D').length).toBeGreaterThan(0);
    expect(screen.getAllByText('Yahoo Finance no publica este dato para la empresa.').length).toBeGreaterThan(0);
    expect(screen.queryByText('0,00 %')).toBeNull();
  });

  it('declara los importes inciertos excluidos del historial', async () => {
    await show({
      dividends: {
        ...dividends,
        uncertain: [{ ex_date: '2026-05-10', currency: 'USD', amounts: [0.2, 0.25] }],
      },
    });

    expect(screen.getByText(/Importe incierto en 10 may 2026/)).toBeVisible();
  });

  it('en ingles traduce las etiquetas y el formato de fecha', async () => {
    cookie.locale = 'en';
    await show();

    expect(screen.getByRole('heading', { name: 'Dividends' })).toBeVisible();
    expect(screen.getByText('Dividend yield')).toBeVisible();
    expect(screen.getByText('Quarterly (4 payments in 12 months)')).toBeVisible();
    expect(screen.getByText('Estimated from the stored history')).toBeVisible();
    expect(screen.getByText('FMP (unofficial)')).toBeVisible();
    expect(screen.getAllByText(/Nov 20, 2026/).length).toBeGreaterThan(0);
  });
});
