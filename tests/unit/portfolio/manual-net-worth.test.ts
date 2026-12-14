import { describe, expect, it } from 'vitest';

import {
  isManualNetWorthStale,
  manualNetWorthTotals,
  signedManualAmount,
  type ManualNetWorthItem,
} from '@/lib/portfolio/manual-net-worth';

function item(partial: Partial<ManualNetWorthItem>): ManualNetWorthItem {
  return {
    id: 1,
    kind: 'real_estate',
    label: 'Piso',
    currency: 'EUR',
    amount: 0,
    quantity: null,
    symbol: null,
    source: 'manual',
    verified: false,
    as_of: '2026-11-30',
    ...partial,
  };
}

describe('patrimonio manual', () => {
  it('la deuda resta y el resto suma', () => {
    expect(signedManualAmount(item({ kind: 'debt', amount: 100 }))).toBe(-100);
    expect(signedManualAmount(item({ kind: 'crypto', amount: 100 }))).toBe(100);
    expect(signedManualAmount(item({ kind: 'real_estate', amount: 100 }))).toBe(100);
  });

  it('totales por divisa sin mezclar monedas', () => {
    const totals = manualNetWorthTotals([
      item({ id: 1, kind: 'real_estate', amount: 300_000 }),
      item({ id: 2, kind: 'debt', amount: 180_000, as_of: '2026-11-15' }),
      item({ id: 3, kind: 'crypto', amount: 10_000 }),
      item({ id: 4, kind: 'debt', currency: 'USD', amount: 5_000 }),
    ]);
    expect(totals).toEqual([
      {
        currency: 'EUR',
        assets: 310_000,
        debts: 180_000,
        net: 130_000,
        item_count: 3,
        oldest_as_of: '2026-11-15',
      },
      {
        currency: 'USD',
        assets: 0,
        debts: 5_000,
        net: -5_000,
        item_count: 1,
        oldest_as_of: '2026-11-30',
      },
    ]);
  });

  it('sin partidas no hay total (no un cero inventado)', () => {
    expect(manualNetWorthTotals([])).toEqual([]);
  });

  it('una foto de más de 90 días se declara desfasada', () => {
    expect(isManualNetWorthStale('2026-08-01', '2026-11-30')).toBe(true);
    expect(isManualNetWorthStale('2026-11-01', '2026-11-30')).toBe(false);
    expect(isManualNetWorthStale('no-es-fecha', '2026-11-30')).toBe(false);
  });
});
