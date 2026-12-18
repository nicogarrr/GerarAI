import { describe, expect, it } from 'vitest';

import { badgeLabel, decrementOpenCount, parseOpenAlertsCount, pendingReviewCount, severitySummary } from '@/lib/alerts/badge';

describe('parseOpenAlertsCount', () => {
  it('acepta un conteo que cuadra por severidad', () => {
    expect(parseOpenAlertsCount({
      open: 6, critical: 1, high: 1, medium: 2, low: 1, info: 1,
    })).toEqual({ open: 6, critical: 1, high: 1, medium: 2, low: 1, info: 1 });
  });

  it('sin dato o con desglose que no cuadra no afirma nada', () => {
    expect(parseOpenAlertsCount(null)).toBeNull();
    expect(parseOpenAlertsCount({ open: 743, critical: 1, medium: 2 })).toBeNull();
    expect(parseOpenAlertsCount({ open: -1 })).toBeNull();
    expect(parseOpenAlertsCount({ open: 1.5, critical: 1 })).toBeNull();
    expect(parseOpenAlertsCount('6')).toBeNull();
    expect(parseOpenAlertsCount({ open: 2 ** 53, high: 2 ** 53 })).toBeNull();
  });
});

describe('badgeLabel', () => {
  it('numera lo mismo que la bandeja: crítica+alta por revisar', () => {
    expect(badgeLabel(null)).toBeNull();
    expect(badgeLabel({ open: 0, critical: 0, high: 0, medium: 0, low: 0, info: 0 })).toBeNull();
    // Miles de medium/low/info sin nada accionable: sin badge, no «99+».
    expect(badgeLabel({ open: 4953, critical: 0, high: 0, medium: 700, low: 2000, info: 2253 })).toBeNull();
    // Caso producción 2026-12-15: badge 14 (solo críticas) frente a
    // «61 por revisar» en la bandeja; descartar una alta no lo bajaba.
    expect(badgeLabel({ open: 2167, critical: 14, high: 47, medium: 700, low: 1000, info: 406 })).toBe('61');
    expect(badgeLabel({ open: 3, critical: 0, high: 1, medium: 2, low: 0, info: 0 })).toBe('1');
    expect(badgeLabel({ open: 59, critical: 0, high: 59, medium: 0, low: 0, info: 0 })).toBe('59');
    expect(badgeLabel({ open: 1000, critical: 999, high: 0, medium: 1, low: 0, info: 0 })).toBe('999');
    expect(badgeLabel({ open: 1001, critical: 1000, high: 1, medium: 0, low: 0, info: 0 })).toBe('999+');
  });
});

describe('pendingReviewCount (definición canónica Inicio/campana/bandeja)', () => {
  it('es crítica+alta del mismo conteo: Inicio y campana numeran lo mismo', () => {
    // Re-test 2026-12-18 (308a2adc): Inicio decía «3 requieren acción
    // hoy» (resumen de backlog) con la campana en 74. Con la fuente
    // única, el número de Inicio es el del badge.
    const count = { open: 4660, critical: 20, high: 54, medium: 2000, low: 1500, info: 1086 };
    expect(pendingReviewCount(count)).toBe(74);
    expect(badgeLabel(count)).toBe('74');
    expect(pendingReviewCount({ open: 3, critical: 0, high: 0, medium: 3, low: 0, info: 0 })).toBe(0);
  });
});

describe('decrementOpenCount', () => {
  it('descartar una alta baja badge y total al instante, sin tocar el resto', () => {
    const count = { open: 61, critical: 14, high: 47, medium: 0, low: 0, info: 0 };
    const next = decrementOpenCount(count, 'high');
    expect(next).toEqual({ open: 60, critical: 14, high: 46, medium: 0, low: 0, info: 0 });
    expect(badgeLabel(next)).toBe('60');
    // No muta el conteo recibido: la relectura del servidor manda después.
    expect(count.high).toBe(47);
  });

  it('no inventa descuentos: cubeta a cero o severidad desconocida', () => {
    const count = { open: 2, critical: 0, high: 0, medium: 2, low: 0, info: 0 };
    expect(decrementOpenCount(count, 'critical')).toBe(count);
    expect(decrementOpenCount(count, 'urgente')).toBe(count);
    expect(decrementOpenCount({ open: 0, critical: 0, high: 0, medium: 0, low: 0, info: 0 }, 'high').open).toBe(0);
  });
});

describe('severitySummary', () => {
  it('discrimina: el total no se etiqueta como crítico', () => {
    const labels = { critical: 'Crítica', high: 'Alta', medium: 'Media', low: 'Baja', info: 'Info' } as const;
    expect(severitySummary(
      { open: 6, critical: 1, high: 0, medium: 4, low: 1, info: 0 },
      (severity) => labels[severity],
    )).toBe('Crítica ×1 · Media ×4 · Baja ×1');
  });
});
