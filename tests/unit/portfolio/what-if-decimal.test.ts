import { describe, expect, it } from 'vitest';

import { whatIfDecimal, whatIfDefaultQuantity } from '@/lib/portfolio/what-if-decimal';

describe('whatIfDefaultQuantity', () => {
  it('el valor por defecto nunca nace rechazado por el formulario', () => {
    for (const q of [10, 0.5, 1.1234567, 0.0000015, 123456789.1234567]) {
      const text = whatIfDefaultQuantity(q);
      expect(text).not.toBe('');
      expect(whatIfDecimal(text, 6)).not.toBeNull();
      expect(Number(text)).toBeGreaterThan(0);
      expect(Number(text)).toBeLessThanOrEqual(q);
    }
  });
  it('sin cantidad positiva utilizable devuelve vacío', () => {
    expect(whatIfDefaultQuantity(0)).toBe('');
    expect(whatIfDefaultQuantity(-3)).toBe('');
    expect(whatIfDefaultQuantity(0.0000001)).toBe('');
    expect(whatIfDefaultQuantity(Number.NaN)).toBe('');
  });
});
