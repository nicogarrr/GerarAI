import { describe, expect, it } from 'vitest';

import { canonicalDividendYield, canonicalPayout } from '@/lib/research/canonical-dividend';

/**
 * Auditoría 7, hallazgo e: una sola rentabilidad por dividendo (DPS /
 * precio vivo) y un solo payout (DPS / BPA TTM, el mismo BPA que el PER).
 */
describe('canonical-dividend (auditoría 7, hallazgo e)', () => {
  it('yield = DPS / precio vivo', () => {
    // NVDA: DPS 1,00 US$ / precio vivo 125,15 US$ = 0,80 %, no 0,39 %.
    expect(canonicalDividendYield(1.0, 125.15)).toBeCloseTo(0.00799, 5);
    expect(canonicalDividendYield(1.08, 341.4)).toBeCloseTo(0.00316, 5);
    expect(canonicalDividendYield(1.0, null)).toBeNull();
    expect(canonicalDividendYield(0, 125.15)).toBeNull();
    expect(canonicalDividendYield(null, 125.15)).toBeNull();
  });

  it('payout = DPS / BPA TTM, el mismo BPA que alimenta el PER', () => {
    // NVDA: 1,00 / 7,91 (BPA TTM) = 12,6 %; con el BPA 9,52 daría 10,5 %:
    // por eso el payout 5,6 % auditado no reconciliaba con ningún BPA.
    expect(canonicalPayout(1.0, 7.91)).toBeCloseTo(0.1264, 4);
    expect(canonicalPayout(1.0, 9.52)).toBeCloseTo(0.105, 3);
    expect(canonicalPayout(1.0, 0)).toBeNull();
    expect(canonicalPayout(1.0, null)).toBeNull();
  });
});
