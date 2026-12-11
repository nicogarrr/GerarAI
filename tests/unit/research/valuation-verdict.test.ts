import { describe, expect, it } from 'vitest';

import { valuationVerdict } from '@/lib/research/valuation-verdict';

describe('valuationVerdict', () => {
  it('barata con upside >= 15 % (precio por debajo del valor estimado)', () => {
    expect(valuationVerdict({ price: 100, fairValue: 115 })).toEqual({ kind: 'barata', upside: 0.15 });
    expect(valuationVerdict({ price: 100, fairValue: 200 }).kind).toBe('barata');
  });

  it('cara con upside <= -15 % (precio por encima del valor estimado)', () => {
    expect(valuationVerdict({ price: 100, fairValue: 85 })).toEqual({ kind: 'cara', upside: -0.15 });
    expect(valuationVerdict({ price: 200, fairValue: 100 }).kind).toBe('cara');
  });

  it('razonable dentro de ±15 %', () => {
    expect(valuationVerdict({ price: 100, fairValue: 110 })).toEqual({ kind: 'razonable', upside: 0.1 });
    expect(valuationVerdict({ price: 100, fairValue: 90 }).kind).toBe('razonable');
    expect(valuationVerdict({ price: 100, fairValue: 100 }).kind).toBe('razonable');
  });

  it('sin_datos sin precio válido o sin valor', () => {
    expect(valuationVerdict({ price: null, fairValue: 100 })).toEqual({ kind: 'sin_datos', upside: null });
    expect(valuationVerdict({ price: 100, fairValue: null })).toEqual({ kind: 'sin_datos', upside: null });
    expect(valuationVerdict({ price: 0, fairValue: 100 }).kind).toBe('sin_datos');
    expect(valuationVerdict({ price: 100, fairValue: 0 }).kind).toBe('sin_datos');
    expect(valuationVerdict({ price: Number.NaN, fairValue: 100 }).kind).toBe('sin_datos');
  });
});
