import { describe, expect, it } from 'vitest';
import { currencySymbolEs, formatMoney, formatMoneyCompact, formatPrice } from '@/lib/format';

// Yahoo cotiza Londres en peniques («GBp»). Intl ignora mayúsculas en el código
// de divisa: formatMoney(118.25, 'GBp') salía «118,25 GBP» (libras, x100).
const nb = (s: string) => s.replace(/\u00a0|\u202f/g, ' ');

describe('peniques (GBp/GBX) se muestran como peniques', () => {
  it('formatMoney y formatPrice nunca rotulan peniques como libras', () => {
    expect(nb(formatMoney(118.25, 'GBp'))).toBe('118,25 p');
    expect(nb(formatMoney(4215, 'GBX'))).toBe('4.215,00 p');
    expect(nb(formatPrice(118.25, 'GBp'))).toBe('118,25 p');
    expect(nb(formatPrice(-0.004, 'GBp'))).toBe('-0,004 p');
    for (const s of [formatMoney(118.25, 'GBp'), formatPrice(118.25, 'GBX')]) {
      expect(s).not.toMatch(/GBP|GBX|£/);
    }
  });
  it('respeta las opciones de decimales', () => {
    expect(nb(formatMoney(1234.5, 'GBp', { maximumFractionDigits: 0, minimumFractionDigits: 0 }))).toBe('1.235 p');
  });
  it('compactos y símbolo', () => {
    expect(currencySymbolEs('GBp')).toBe('p');
    expect(nb(formatMoneyCompact(35.7e6, 'GBp'))).toBe('35,7 M p');
  });
  it('las libras siguen siendo libras', () => {
    expect(nb(formatMoney(118.25, 'GBP'))).toBe('118,25 GBP');
    expect(currencySymbolEs('GBP')).toBe('GBP');
  });
  it('tramo penny 0,01–1: hasta 4 decimales, sin colapsar a «0,01»', () => {
    expect(nb(formatPrice(0.0104, 'USD'))).toBe('0,0104 US$');
    expect(nb(formatPrice(0.0149, 'USD'))).toBe('0,0149 US$');
    expect(nb(formatPrice(0.1234, 'USD'))).toBe('0,1234 US$');
    expect(nb(formatPrice(0.5, 'USD'))).toBe('0,50 US$');
    expect(nb(formatPrice(0.01, 'USD'))).toBe('0,01 US$');
    expect(nb(formatPrice(1.004, 'USD'))).toBe('1,00 US$');
    // Peniques penny: 0,45 p no es «0,45» redondeado a 2 decimales de libra.
    expect(nb(formatPrice(0.4567, 'GBp'))).toBe('0,4567 p');
  });
});
