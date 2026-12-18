import { describe, expect, it } from 'vitest';
import type { AnalystTargets } from '@/lib/research/analyst-targets';
import type { ResearchTtm } from '@/lib/research/ttm-display';

import {
  canonical52WeekRange,
  canonicalAnalystTarget,
  canonicalDividendYield,
  canonicalEpsTtm,
  canonicalEpsTtmPeriodEnd,
  canonicalEpsTtmProvenance,
  canonicalNetDebt,
  canonicalOneYearReturn,
  canonicalPayout,
  canonicalPer,
  canonicalRoic,
} from '@/lib/research/canonical-metrics';

/**
 * Auditoría 6, hallazgo 5: una sola definición por métrica. Estos tests
 * fijan el contrato canónico: PER = precio vivo / BPA TTM, objetivo =
 * media del consenso, rango de 52 semanas incluyendo el precio vivo,
 * deuda neta de una sola fuente, payout con el mismo BPA que el PER.
 */
describe('canonical-metrics (auditoría 6, hallazgo 5)', () => {
  it('usa BPA diluido TTM oficial con su unidad; no mezcla FY ni convierte divisas', () => {
    const eps = {
      metric: 'eps_diluted', basis: 'TTM', provenance: 'OFICIAL',
      unit: 'USD/shares', value: '7.91', period_end: '2026-09-30', label: 'BPA diluido',
    } as const;
    const ttm: ResearchTtm = { ticker: 'NVDA', formula: 'Suma trimestral', as_of: eps.period_end, metrics: [eps] };
    const quote = { price: 125.15, currency: 'USD' };
    const extracted = canonicalEpsTtm(ttm);
    expect(extracted).toEqual({ value: 7.91, currency: 'USD' });
    // La fecha que fecha el PER: el cierre del mismo hecho canónico.
    expect(canonicalEpsTtmPeriodEnd(ttm)).toBe('2026-09-30');
    expect(canonicalEpsTtmPeriodEnd({ ...ttm, metrics: [{ ...eps, basis: 'FY' }] })).toBeNull();
    expect(canonicalEpsTtmPeriodEnd({ ...ttm, metrics: [{ ...eps, period_end: null }] })).toBeNull();
    expect(canonicalEpsTtmPeriodEnd(null)).toBeNull();
    // Procedencia del mismo hecho (A15-6): OFICIAL/INFERIDO, nunca SIN_DATOS.
    expect(canonicalEpsTtmProvenance(ttm)).toBe('OFICIAL');
    expect(canonicalEpsTtmProvenance({ ...ttm, metrics: [{ ...eps, provenance: 'INFERIDO' }] })).toBe('INFERIDO');
    expect(canonicalEpsTtmProvenance({ ...ttm, metrics: [{ ...eps, provenance: 'SIN_DATOS' }] })).toBeNull();
    expect(canonicalEpsTtmProvenance(null)).toBeNull();
    expect(canonicalPer(quote, extracted)).toBeCloseTo(15.82, 2);
    expect(canonicalPer(quote, { value: 0, currency: 'USD' })).toBeNull();
    expect(canonicalPer(quote, { value: -3, currency: 'USD' })).toBeNull();
    expect(canonicalPer(quote, { value: 7.91, currency: 'EUR' })).toBeNull();
    expect(canonicalPer({ price: 400, currency: 'GBp' }, { value: 1, currency: 'EUR' })).toBeNull();
    expect(canonicalPer(null, extracted)).toBeNull();
    expect(canonicalEpsTtm({ ...ttm, metrics: [{ ...eps, basis: 'FY' }] })).toBeNull();
    expect(canonicalEpsTtm({ ...ttm, metrics: [{ ...eps, unit: 'USD' }] })).toBeNull();
  });

  it.each(['XYZ', 'BPS', 'PCT', 'USX'])('no calcula PER con dos entradas que declaran %s', (currency) => {
    // Matching strings are not evidence that either input declares a currency.
    expect(canonicalPer({ price: 62, currency }, { value: 3.10, currency })).toBeNull();
  });

  it.each(['XYZ', 'BPS', 'PCT', 'USX'])('no publica BPA canónico, fecha ni payout si la unidad es %s por acción', (currency) => {
    const ttm: ResearchTtm = {
      ticker: 'FIXTURE', formula: '', as_of: '2026-09-30', metrics: [{
        metric: 'eps_diluted', basis: 'TTM', provenance: 'OFICIAL',
        unit: `${currency}/share`, value: '3.10', period_end: '2026-09-30', label: 'BPA diluido',
      }],
    };
    expect(canonicalEpsTtm(ttm)).toBeNull();
    expect(canonicalEpsTtmPeriodEnd(ttm)).toBeNull();
    expect(canonicalEpsTtmProvenance(ttm)).toBeNull();
    expect(canonicalPayout(1, canonicalEpsTtm(ttm)?.value)).toBeNull();
  });

  it('conserva CNY del hecho de reporte y no sustituye la divisa del listado', () => {
    // Contract: TTM serializes the filing's CNY/share, independently of a USD listing.
    const ttm: ResearchTtm = {
      ticker: 'FIXTURE', formula: '', as_of: '2026-09-30', metrics: [{
        metric: 'eps_diluted', basis: 'TTM', provenance: 'OFICIAL',
        unit: 'CNY/share', value: '3.10', period_end: '2026-09-30', label: 'BPA diluido',
      }],
    };
    expect(canonicalEpsTtm(ttm)).toEqual({ value: 3.10, currency: 'CNY' });
    expect(canonicalEpsTtmPeriodEnd(ttm)).toBe('2026-09-30');
    expect(canonicalEpsTtmProvenance(ttm)).toBe('OFICIAL');
    expect(canonicalPer({ price: 62, currency: 'CNY' }, canonicalEpsTtm(ttm))).toBeCloseTo(20);
    expect(canonicalPer({ price: 62, currency: 'USD' }, canonicalEpsTtm(ttm))).toBeNull();
  });

  it('no admite una cantidad escalada ni por acción como código en las entradas del cociente', () => {
    for (const currency of ['USD/share', 'USD_millions']) {
      expect(canonicalPer({ price: 62, currency }, { value: 3.10, currency })).toBeNull();
    }
  });

  it.each(['GBp', 'GBX'])('conserva los hechos al convertir %s a GBP para el PER, sin FX', (currency) => {
    expect(canonicalPer({ price: 250.5, currency }, { value: 0.20, currency: 'GBP' })).toBeCloseTo(12.525, 8);
    expect(canonicalPer({ price: 250.5, currency }, { value: 0.20, currency: 'USD' })).toBeNull();
    expect(canonicalPer({ price: 250.5, currency }, { value: 0.20, currency: 'GBP' }, 'unknown')).toBeNull();
    expect(canonicalPer({ price: 250.5, currency }, { value: 0.20, currency: 'GBP' }, 2)).toBeCloseTo(6.2625, 8);
    expect(canonicalPer({ price: 250.5, currency }, { value: 0, currency: 'GBP' })).toBeNull();
  });

  it('usa la media anidada, la divisa y el fetched_at de AnalystTargets', () => {
    const targets: AnalystTargets = {
      status: 'available', consensus: { mean: 245.24, median: 230, low: 150, high: 300 },
      symbol: 'NVDA', source: 'Yahoo', rows: [], currency: 'USD', fetched_at: 1796976000,
    };
    expect(canonicalAnalystTarget(targets)).toEqual({ value: 245.24, currency: 'USD', fetchedAt: 1796976000 });
    expect(canonicalAnalystTarget({ ...targets, consensus: { median: 230 } })).toBeNull();
    expect(canonicalAnalystTarget({ ...targets, currency: null })).toBeNull();
    expect(canonicalAnalystTarget(null)).toBeNull();
  });

  it('solo permite ampliar el rango con una cotización de unidad verificada e idéntica', () => {
    const range = { low: 125.53, high: 200 };
    expect(canonical52WeekRange(range, 125.15, 'USD', 'USD')).toEqual({ low: 125.15, high: 200, extended: true });
    for (const unit of ['EUR', null]) {
      expect(canonical52WeekRange(range, 125.15, 'USD', unit)).toEqual({ ...range, extended: false });
    }
    expect(canonical52WeekRange(range, 125.15, 'GBP', 'GBp')).toEqual({ ...range, extended: false });
    expect(canonical52WeekRange(range, null, 'USD', 'USD')).toEqual({ ...range, extended: false });
    expect(canonical52WeekRange(null, 150, 'USD', 'USD')).toBeNull();
    expect(canonical52WeekRange({ low: 200, high: 100 }, 150, 'USD', 'USD')).toBeNull();
  });

  it('deuda neta = deuda total − caja − inversiones a corto plazo, de una sola fuente', () => {
    const source = { provider: 'SEC', asOf: '2026-01-25' };
    expect(
      canonicalNetDebt({ totalDebt: 10000, cashAndEquivalents: 5000, shortTermInvestments: 2000, source }),
    ).toEqual({ value: 3000, source });
    // Sin fuente no hay cifra: una afirmación sin fuente no se muestra.
    expect(
      canonicalNetDebt({ totalDebt: 10000, cashAndEquivalents: 5000, shortTermInvestments: 2000, source: null }),
    ).toBeNull();
    expect(
      canonicalNetDebt({ totalDebt: 10000, cashAndEquivalents: 5000, source }),
    ).toBeNull();
    expect(canonicalNetDebt({ totalDebt: 10000, cashAndEquivalents: 5000, shortTermInvestments: null, source })).toBeNull();
    expect(canonicalNetDebt({ totalDebt: 10000, cashAndEquivalents: 5000, shortTermInvestments: 0, source })).toEqual({ value: 5000, source });
  });

  it('ROIC = NOPAT / capital invertido medio; sin denominador no hay ROIC', () => {
    expect(canonicalRoic(100, 80)).toBeCloseTo(1.25, 10);
    expect(canonicalRoic(100, 0)).toBeNull();
    expect(canonicalRoic(null, 80)).toBeNull();
  });

  it('rentabilidad a 1 año = precio hoy / precio hace 365 días − 1', () => {
    expect(canonicalOneYearReturn(125.15, 194.8)).toBeCloseTo(-0.3575, 4);
    expect(canonicalOneYearReturn(125.15, null)).toBeNull();
  });

  it('dividendo canónico: yield = DPS / precio vivo; payout = DPS / BPA TTM', () => {
    // Auditoría 7 (e): NVDA DPS 1,00 / precio 125,15 = 0,80 %, no 0,39 %.
    expect(canonicalDividendYield(1.0, 125.15)).toBeCloseTo(0.00799, 5);
    // Payout con el MISMO BPA TTM que el PER (7,91): 1,00 / 7,91 = 12,6 %.
    expect(canonicalPayout(1.0, 7.91)).toBeCloseTo(0.1264, 4);
    expect(canonicalDividendYield(1.0, null)).toBeNull();
    expect(canonicalPayout(1.0, 0)).toBeNull();
  });

  it('ADR (A19): precio y DPS por ADR contra BPA por ordinaria dividen por el ratio', () => {
    // TSM-like: 1 ADR = 5 ordinarias. Precio ADR 250, BPA ordinaria 2,50:
    // PER = (250/5)/2,50 = 20x, no 100x (el del screener/Cerebro es 20x).
    const quote = { price: 250, currency: 'USD' };
    const eps = { value: 2.5, currency: 'USD' };
    expect(canonicalPer(quote, eps, 5)).toBeCloseTo(20, 9);
    expect(canonicalPer(quote, eps)).toBeCloseTo(100, 9);
    // DPS por ADR 5,00: payout = (5/5)/2,50 = 40 %, no 200 %.
    expect(canonicalPayout(5.0, 2.5, 5)).toBeCloseTo(0.4, 9);
    // ADR sin ratio válido: N/D, nunca el múltiplo inflado.
    expect(canonicalPer(quote, eps, 'unknown')).toBeNull();
    expect(canonicalPayout(5.0, 2.5, 'unknown')).toBeNull();
  });
});

describe('BPA canónico sin absurdos ni fuentes mezcladas', () => {
  const eps = {
    metric: 'eps_diluted', basis: 'TTM', provenance: 'OFICIAL',
    unit: 'USD/share', value: '7.91', period_end: '2026-09-30', label: 'BPA diluido',
  } as const;
  const ttm = (metrics: ResearchTtm['metrics']): ResearchTtm =>
    ({ ticker: 'FIXTURE', formula: '', as_of: eps.period_end, metrics });
  it('BPA de millones por acción es N/D en BPA, PER y payout', () => {
    const absurd = ttm([{ ...eps, value: '17600000' }]);
    expect(canonicalEpsTtm(absurd)).toBeNull();
    expect(canonicalEpsTtmPeriodEnd(absurd)).toBeNull();
    expect(canonicalPer({ price: 125, currency: 'USD' }, { value: 17600000, currency: 'USD' })).toBeNull();
    expect(canonicalPayout(1, 17600000)).toBeNull();
  });
  it('duplicados TTM que discrepan no se resuelven eligiendo el primero', () => {
    expect(canonicalEpsTtm(ttm([eps, { ...eps, value: '3.10' }]))).toBeNull();
    expect(canonicalEpsTtm(ttm([eps, { ...eps, period_end: '2026-06-30' }]))).toBeNull();
    expect(canonicalEpsTtm(ttm([eps, eps]))).toEqual({ value: 7.91, currency: 'USD' });
  });
});
