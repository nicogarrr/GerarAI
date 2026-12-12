import { describe, expect, it } from 'vitest';

import { canonicalDividendYield, dividendYieldReading } from '@/lib/research/canonical-dividend';
import type { KeyStats } from '@/lib/research/key-stats';

const stats: KeyStats = { symbol: 'TEST', adr_ratio_unknown: false, fetched_at: 0, currency: 'USD', dividend_rate: 1, provider_dividend_yield: 0.004 };

describe('canonical-dividend', () => {
  it('calcula el rendimiento solo con el mismo par de unidades verificadas', () => {
    expect(canonicalDividendYield(1.0, 125.15, 'USD', 'USD')).toBeCloseTo(0.00799, 5);
    expect(canonicalDividendYield(1.0, null, 'USD', 'USD')).toBeNull();
    expect(canonicalDividendYield(0, 125.15, 'USD', 'USD')).toBeNull();
    expect(canonicalDividendYield(null, 125.15, 'USD', 'USD')).toBeNull();
    expect(canonicalDividendYield(1.0, 125.15, 'USD', 'EUR')).toBeNull();
    expect(canonicalDividendYield(1.0, 125.15, 'GBP', 'GBX')).toBeNull();
    expect(canonicalDividendYield(1.0, 125.15, null, 'USD')).toBeNull();
    expect(canonicalDividendYield(1.0, 125.15, 'USD', null)).toBeNull();
  });

  it('marca el ratio del proveedor si no hay unidades comparables y declara N/D si tampoco existe', () => {
    expect(dividendYieldReading(stats, 100, 'USD')).toEqual({ value: 0.01, kind: 'derived' });
    expect(dividendYieldReading(stats, 100, 'EUR')).toEqual({ value: 0.004, kind: 'provider' });
    expect(dividendYieldReading({ ...stats, provider_dividend_yield: null }, 100, 'EUR')).toBeNull();
    expect(dividendYieldReading(null, 100, 'USD')).toBeNull();
    // Sin dividendo: 0 real del proveedor (como el screener), no N/D.
    expect(dividendYieldReading({ ...stats, dividend_rate: null, provider_dividend_yield: 0 }, 100, 'USD', { providerFallback: false }))
      .toEqual({ value: 0, kind: 'provider' });
  });
});
