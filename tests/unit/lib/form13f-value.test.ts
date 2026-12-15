import { describe, expect, it } from 'vitest';

import { form13fValueToUsd } from '@/lib/form13f-value';

describe('form13fValueToUsd (escala 13F)', () => {
  it('antes del cambio de esquema el valor va en miles de dólares', () => {
    expect(form13fValueToUsd(1_234, '2022-09-30')).toBe(1_234_000);
  });
  it('desde el informe del 31/12/2022 va en dólares enteros', () => {
    expect(form13fValueToUsd(1_234_000, '2022-12-31')).toBe(1_234_000);
  });
  it('con fecha de presentación manda el esquema EDGAR del 03/01/2023', () => {
    // Informe antiguo presentado ya con el esquema nuevo: dólares, no miles.
    expect(form13fValueToUsd(1_234_000, '2022-09-30', '2023-02-01')).toBe(1_234_000);
    expect(form13fValueToUsd(1_234, '2022-09-30', '2022-11-14')).toBe(1_234_000);
  });
  it('sin valor o sin fecha no inventa escala', () => {
    expect(form13fValueToUsd(null, '2026-03-31')).toBeNull();
    expect(form13fValueToUsd(1_234, null)).toBeNull();
    expect(form13fValueToUsd(Number.NaN, '2026-03-31')).toBeNull();
  });
});
