import { describe, expect, it } from 'vitest';

import {
  createFormatters,
  formatCompact,
  formatConfidence,
  formatDateNumeric,
  formatDateTime,
  formatMoney,
  formatPercent,
} from '@/lib/format';
import { formatProvenanceValue } from '@/lib/research/provenance-format';
import { thesisMoney } from '@/lib/research/thesis-number-format';
import { bottleneckText } from '@/lib/research/bottleneck-text';
import { usd } from '@/app/(root)/inversores/_components/format';

// Auditoría 5ab72dc7 (formato): es-ES consistente en moneda/fecha/hora/%,
// espacio visible antes de divisa y %, miles siempre agrupados, escala 13F.
describe('formato es-ES consistente', () => {
  it('moneda: espacio normal antes de la divisa, nunca NBSP pegado', () => {
    expect(formatMoney(44.85, 'GBP')).toBe('44,85 GBP');
    expect(formatMoney(44.85, 'GBP')).not.toMatch(/\u00a0|\u202f/);
    expect(thesisMoney(44.85, 'GBP')).toBe('44,85 GBP');
    expect(formatProvenanceValue(44.85, 'GBP')).toBe('44,85 GBP');
  });

  it('porcentaje: miles agrupados y espacio antes de %', () => {
    expect(formatPercent(12.345)).toBe('1.234,5 %');
    expect(formatPercent(0.15)).toBe('15,0 %');
    expect(formatPercent(0.15, {}, undefined, 'en')).toBe('15.0%');
    expect(formatConfidence(0.9)).toBe('90 %');
    expect(createFormatters('en').formatConfidence(0.9)).toBe('90%');
    expect(formatProvenanceValue(0.144, 'decimal')).toBe('14,4 %');
  });

  it('miles: 4 cifras también con separador (no «1234» junto a «12.345»)', () => {
    expect(formatProvenanceValue(1234, 'count')).toBe('1.234');
    expect(formatProvenanceValue(12345, 'count')).toBe('12.345');
    expect(formatCompact(6500)).toBe('6,5 mil');
  });

  it('fecha numérica dd/mm/aaaa y hora 24 h sin PM en es-ES', () => {
    expect(formatDateNumeric('2026-01-05')).toBe('05/01/2026');
    const conHora = formatDateTime(
      '2026-01-05T17:30:00Z',
      { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', hour12: true, timeZone: 'Europe/Madrid' },
      undefined,
      'es',
    );
    expect(conHora).toContain('18:30');
    expect(conHora).not.toMatch(/PM|p\. m\./i);
  });

  it('13F: miles antes de 2023 y dólares desde el informe 31/12/2022, misma cifra', () => {
    expect(usd(1_234, '2022-09-30')).toBe('1,23 M US$');
    expect(usd(1_234_000, '2022-12-31')).toBe('1,23 M US$');
    expect(usd(null, '2026-03-31')).toBe('N/D');
  });

  it('cuellos: acentuación de la plantilla cerrada', () => {
    expect(bottleneckText('Hipotesis: la logistica y la produccion de la compania segun el analisis', 'es'))
      .toBe('Hipótesis: la logística y la producción de la compañía según el análisis');
  });
});
