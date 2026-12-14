import { describe, expect, it } from 'vitest';
import { ABSENCE_TOKEN, majorityMissing } from '@/lib/absence';

describe('token de ausencia', () => {
  it('es un único guion discreto, no «N/D»', () => {
    expect(ABSENCE_TOKEN).toBe('—');
  });

  it('oculta la columna solo si falta en la mayoría de filas', () => {
    expect(majorityMissing([null, null, 1])).toBe(true);
    expect(majorityMissing([null, 1, 2])).toBe(false);
    expect(majorityMissing([null, null])).toBe(false); // lista corta: no se oculta
    expect(majorityMissing([Number.NaN, undefined, null, 5])).toBe(true);
    expect(majorityMissing([])).toBe(false);
  });
});
