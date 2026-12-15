import { describe, expect, it } from 'vitest';

import { badgeLabel, hasHighAlerts, parseOpenAlertsCount, severitySummary } from '@/lib/alerts/badge';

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
  it('solo críticas con número: la alta no convierte la campana en ruido permanente', () => {
    expect(badgeLabel(null)).toBeNull();
    expect(badgeLabel({ open: 0, critical: 0, high: 0, medium: 0, low: 0, info: 0 })).toBeNull();
    // Miles de medium/low/info sin nada accionable: sin badge, no «99+».
    expect(badgeLabel({ open: 4953, critical: 0, high: 0, medium: 700, low: 2000, info: 2253 })).toBeNull();
    expect(badgeLabel({ open: 3, critical: 0, high: 1, medium: 2, low: 0, info: 0 })).toBeNull();
    expect(badgeLabel({ open: 743, critical: 1, high: 2, medium: 700, low: 40, info: 0 })).toBe('1');
    expect(badgeLabel({ open: 500, critical: 60, high: 50, medium: 390, low: 0, info: 0 })).toBe('60');
    expect(badgeLabel({ open: 1000, critical: 999, high: 0, medium: 1, low: 0, info: 0 })).toBe('999');
    expect(badgeLabel({ open: 1001, critical: 1000, high: 1, medium: 0, low: 0, info: 0 })).toBe('999+');
    // 59 altas sin críticas: sin número en la campana, punto discreto.
    expect(badgeLabel({ open: 59, critical: 0, high: 59, medium: 0, low: 0, info: 0 })).toBeNull();
    expect(hasHighAlerts({ open: 59, critical: 0, high: 59, medium: 0, low: 0, info: 0 })).toBe(true);
    expect(hasHighAlerts({ open: 59, critical: 1, high: 58, medium: 0, low: 0, info: 0 })).toBe(false);
    expect(hasHighAlerts(null)).toBe(false);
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
