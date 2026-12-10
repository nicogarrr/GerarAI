import { describe, expect, it } from 'vitest';
import { createFormatters, formatConfidence, isValidCurrencyCode, formatMoney } from '@/lib/format';
import { etiquetaTipoInstrumento, etiquetaFactor } from '@/lib/labels';

describe('lote 8: createFormatters invoca todos sus closures', () => {
  it('es: cada closure devuelve una cadena usable', () => {
    const f = createFormatters('es');
    const fecha = '2026-12-10T12:00:00Z';
    const salidas: unknown[] = [
      f.na,
      f.noCorrido,
      f.parseLocalizedNumber('1.234,5'),
      f.parseLocalizedNumberDetailed('1.234,5'),
      f.formatNumberForInput(1234.5),
      f.formatNumber(1234.5),
      f.formatMoney(1234.5, 'EUR'),
      f.formatPrice(123.45, 'USD'),
      f.formatCompact(1234567),
      f.formatMoneyCompact(1234567, 'EUR'),
      f.formatMarketCapUsd(2.5e12),
      f.formatMarketCap(2.5e9, 'USD'),
      f.formatPercent(0.1234),
      f.formatConfidence(0.9),
      f.formatCount(2, 'valor', 'valores'),
      f.currencySymbol('EUR'),
      f.formatDate(fecha),
      f.formatMarketDate(fecha),
      f.formatUserDate(fecha),
      f.formatDateTime(fecha),
      f.formatMarketDateTime(fecha),
      f.formatUserDateTime(fecha),
      f.formatGeneratedDate(fecha),
      f.formatTimeAgo('2026-12-10T11:00:00Z', new Date('2026-12-10T12:00:00Z').getTime()),
      f.marginOfSafety(0.25, 100),
      f.formatCompanyName('ACME CORPORATION'),
    ];
    for (const salida of salidas) {
      expect(salida === null || salida === undefined).toBe(false);
    }
    expect(f.locale).toBe('es');
    expect(f.formatConfidence(0.9)).toBe('90%');
    expect(f.currencySymbol('EUR')).toBe('€');
  });

  it('en: el factor N/D pasa a N/A y las fechas a locale en', () => {
    const f = createFormatters('en');
    expect(f.na).toBe('N/A');
    expect(f.formatNumber(null)).toBe('N/A');
    expect(f.currencySymbol('USD')).toBe('$');
    expect(f.formatMoney(1234.5, 'USD')).toContain('1,234.50');
  });

  it('todayLocal existe como propiedad del formatter', () => {
    expect(createFormatters('es').todayLocal).toBeDefined();
  });
});

describe('lote 8: formatConfidence e isValidCurrencyCode', () => {
  it('confianza: null/Infinity es N/D, 0.9 es «90%»', () => {
    expect(formatConfidence(null)).toBe('N/D');
    expect(formatConfidence(undefined)).toBe('N/D');
    expect(formatConfidence(Number.POSITIVE_INFINITY)).toBe('N/D');
    expect(formatConfidence(0.9)).toBe('90%');
    expect(formatConfidence('0.5')).toBe('50%');
  });

  it('isValidCurrencyCode: peniques Yahoo y código ISO válidos, resto no', () => {
    expect(isValidCurrencyCode('GBp')).toBe(true);
    expect(isValidCurrencyCode('GBX')).toBe(true);
    expect(isValidCurrencyCode('EUR')).toBe(true);
    expect(isValidCurrencyCode('E1U')).toBe(false);
    expect(isValidCurrencyCode('EURS')).toBe(false);
    expect(isValidCurrencyCode(null)).toBe(false);
    expect(isValidCurrencyCode('')).toBe(false);
  });

  it('formatMoney con código mal formado cae a formato decimal (rama 184)', () => {
    const out = formatMoney(1234.5, 'XX');
    expect(out).toContain('1.234,50');
    expect(out).not.toContain('€');
  });
});

describe('lote 8: labels.ts, ramas 506 y 679', () => {
  it('etiquetaTipoInstrumento en inglés devuelve el valor del proveedor tal cual', () => {
    expect(etiquetaTipoInstrumento('Common Stock', 'en')).toBe('Common Stock');
  });

  it('etiquetaTipoInstrumento ES con código desconocido devuelve el propio código', () => {
    expect(etiquetaTipoInstrumento('ZZZ', 'es')).toBe('ZZZ');
  });

  it('etiquetaFactor con prefijo adr:N pinta el ratio (rama 679)', () => {
    expect(etiquetaFactor('adr:2', 'es')).toBe('ADR (ratio 2)');
    expect(etiquetaFactor('adr:10', 'en')).toBe('ADR (ratio 10)');
    expect(etiquetaFactor('ADR:3', 'es')).toBe('ADR (ratio 3)');
  });

  it('etiquetaFactor sin adr ni factor conocido capitaliza con espacios', () => {
    expect(etiquetaFactor('factor_nuevo', 'es')).toBe('Factor nuevo');
  });
});
