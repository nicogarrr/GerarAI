import { describe, expect, it } from 'vitest';

import { etfFundPairOverlaps } from '@/lib/portfolio/etf-overlap';

describe('etfFundPairOverlaps', () => {
  it('suma el menor peso de cada empresa común entre dos fondos', () => {
    const pairs = etfFundPairOverlaps([
      { ticker: 'NVDA', sources: [{ fund: 'SMH', weight_pct: 20 }, { fund: 'UFO', weight_pct: 5 }] },
      { ticker: 'AVGO', sources: [{ fund: 'SMH', weight_pct: 8 }, { fund: 'UFO', weight_pct: 10 }] },
      // Una sola vía indirecta no es solape entre fondos.
      { ticker: 'RKLB', sources: [{ fund: 'UFO', weight_pct: 7 }] },
    ]);
    expect(pairs).toEqual([{ fundA: 'SMH', fundB: 'UFO', common: 2, overlapPct: 13 }]);
  });

  it('tres fondos: cada par por separado, ordenado por solape descendente', () => {
    const pairs = etfFundPairOverlaps([
      {
        ticker: 'NVDA',
        sources: [
          { fund: 'NASA', weight_pct: 4 },
          { fund: 'SMH', weight_pct: 20 },
          { fund: 'UFO', weight_pct: 5 },
        ],
      },
    ]);
    expect(pairs).toEqual([
      { fundA: 'SMH', fundB: 'UFO', common: 1, overlapPct: 5 },
      { fundA: 'NASA', fundB: 'SMH', common: 1, overlapPct: 4 },
      { fundA: 'NASA', fundB: 'UFO', common: 1, overlapPct: 4 },
    ]);
  });

  it('sin empresas comunes no inventa un 0 %: el par no aparece', () => {
    expect(etfFundPairOverlaps([])).toEqual([]);
    expect(etfFundPairOverlaps(null)).toEqual([]);
    expect(etfFundPairOverlaps(undefined)).toEqual([]);
  });

  it('descarta pesos imposibles y no cuenta dos veces el mismo fondo', () => {
    const pairs = etfFundPairOverlaps([
      {
        ticker: 'NVDA',
        sources: [
          { fund: 'smh', weight_pct: 20 },
          { fund: 'SMH', weight_pct: 18 },
          { fund: 'UFO', weight_pct: Number.NaN },
          { fund: 'NASA', weight_pct: 150 },
          { fund: 'JEDI', weight_pct: 3 },
        ],
      },
    ]);
    expect(pairs).toEqual([{ fundA: 'JEDI', fundB: 'SMH', common: 1, overlapPct: 3 }]);
  });
});
