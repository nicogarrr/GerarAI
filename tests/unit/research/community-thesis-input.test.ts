import { describe, expect, it } from 'vitest';

import {
  normalizeCommunityTicker,
  parsePriceEurToCents,
  resolveVisibilityPrice,
  validateThesisFile,
  validateThesisTitle,
} from '@/lib/research/community-thesis-input';

describe('precio de la tesis de pago', () => {
  it('acepta el formato español e inglés tal como se escribe', () => {
    expect(parsePriceEurToCents('9')).toEqual({ ok: true, value: 900 });
    expect(parsePriceEurToCents('9,00')).toEqual({ ok: true, value: 900 });
    expect(parsePriceEurToCents('9.50')).toEqual({ ok: true, value: 950 });
    expect(parsePriceEurToCents(' 9,5 € ')).toEqual({ ok: true, value: 950 });
    // Antes «1.000,50» se convertía en NaN y el error decía otra cosa.
    expect(parsePriceEurToCents('1.000,00')).toEqual({ ok: true, value: 100_000 });
    expect(parsePriceEurToCents('1,000.00')).toEqual({ ok: true, value: 100_000 });
    // «1.000» a secas son mil euros, no un euro.
    expect(parsePriceEurToCents('1.000')).toEqual({ ok: true, value: 100_000 });
  });

  it('rechaza separadores repetidos o miles irregulares (antes colaban con otro importe)', () => {
    // «1.2.3» se leía como 1,20 € (tercer segmento descartado).
    expect(parsePriceEurToCents('1.2.3')).toMatchObject({
      ok: false,
      error: 'El precio debe ser un número en euros, por ejemplo 9,00.',
    });
    // «1.2,50» se leía como 1250 € (grupo de miles de dos dígitos).
    expect(parsePriceEurToCents('1.2,50')).toMatchObject({
      ok: false,
      error: 'El precio debe ser un número en euros, por ejemplo 9,00.',
    });
    expect(parsePriceEurToCents('12,3.50')).toMatchObject({ ok: false });
    expect(parsePriceEurToCents('1.2.3,4')).toMatchObject({ ok: false });
    // Las formas válidas no se rompen: miles regulares, decimal con coma
    // y entero sin agrupar.
    expect(parsePriceEurToCents('1.000')).toEqual({ ok: true, value: 100_000 });
    expect(parsePriceEurToCents('12,50')).toEqual({ ok: true, value: 1250 });
    expect(parsePriceEurToCents('999,99')).toEqual({ ok: true, value: 99_999 });
    expect(parsePriceEurToCents('999.99')).toEqual({ ok: true, value: 99_999 });
  });

  it('rechaza con el motivo exacto, no con un genérico', () => {
    for (const raw of ['', 'abc', '9a', '1,2,3']) {
      const result = parsePriceEurToCents(raw);
      expect(result.ok, raw).toBe(false);
    }
    expect(parsePriceEurToCents('-5')).toMatchObject({ ok: false });
    expect(parsePriceEurToCents('0,00')).toEqual({
      ok: false, error: 'El precio debe ser mayor que cero.',
    });
    expect(parsePriceEurToCents('9,999')).toMatchObject({
      ok: false, error: expect.stringContaining('dos decimales'),
    });
    expect(parsePriceEurToCents('2.500')).toMatchObject({
      ok: false, error: expect.stringContaining('1.000 €'),
    });
  });
});

describe('visibilidad y precio como pareja', () => {
  it('de pago sin precio falla aquí, no tras subir el archivo', () => {
    expect(resolveVisibilityPrice('paid', '', { strictPrice: true })).toMatchObject({
      ok: false, error: expect.stringContaining('necesita un precio'),
    });
    expect(resolveVisibilityPrice('paid', '9,00')).toEqual({
      ok: true, value: { visibility: 'paid', priceCents: 900 },
    });
  });

  it('precio escrito en una tesis privada no se pierde en silencio al subir', () => {
    expect(resolveVisibilityPrice('private', '9,00', { strictPrice: true }))
      .toMatchObject({ ok: false, error: expect.stringContaining('«De pago»') });
    // Al pasar una de pago a pública el precio precargado no bloquea.
    expect(resolveVisibilityPrice('public', '9.00')).toEqual({
      ok: true, value: { visibility: 'public', priceCents: null },
    });
    expect(resolveVisibilityPrice('friends', '')).toMatchObject({ ok: false });
  });
});

describe('ticker, título y archivo', () => {
  it('normaliza el ticker y rechaza nombres e inventados largos', () => {
    expect(normalizeCommunityTicker(' san.mc ')).toEqual({ ok: true, value: 'SAN.MC' });
    expect(normalizeCommunityTicker('')).toEqual({ ok: true, value: null });
    expect(normalizeCommunityTicker('BRK.B')).toEqual({ ok: true, value: 'BRK.B' });
    for (const raw of ['ZZZZNOPE', 'Apple Inc', 'AAPL US', '¡AAPL!']) {
      expect(normalizeCommunityTicker(raw), raw).toMatchObject({
        ok: false, error: expect.stringContaining('no parece un símbolo'),
      });
    }
  });

  it('título de espacios o de un carácter no pasa', () => {
    expect(validateThesisTitle('  ')).toMatchObject({ ok: false });
    expect(validateThesisTitle('A')).toMatchObject({ ok: false });
    expect(validateThesisTitle('  Mi tesis  ')).toEqual({ ok: true, value: 'Mi tesis' });
  });

  it('sin archivo, formato ilegible y archivo enorme dicen qué cambiar', () => {
    expect(validateThesisFile(null)).toEqual({
      ok: false, error: 'Elige el archivo de tu tesis.',
    });
    expect(validateThesisFile({ name: 'tesis.zip', size: 10 })).toMatchObject({
      ok: false, error: expect.stringContaining('PDF'),
    });
    // 10 MB entra: el límite alineado con el backend es 15 MB, no 4.
    expect(validateThesisFile({ name: 'tesis.pdf', size: 10 * 1024 * 1024 }))
      .toEqual({ ok: true, value: true });
    expect(validateThesisFile({ name: 'tesis.pdf', size: 16 * 1024 * 1024 }))
      .toMatchObject({ ok: false, error: expect.stringContaining('máximo es 15 MB') });
    expect(validateThesisFile({ name: 'tesis.PDF', size: 10 })).toEqual({
      ok: true, value: true,
    });
  });
});

it.each(['A%41PL', 'ß', 'ſAN', 'ıBM'])('no cambia la identidad del símbolo introducido: %s', (raw) => {
  expect(normalizeCommunityTicker(raw)).toMatchObject({ ok: false });
});
