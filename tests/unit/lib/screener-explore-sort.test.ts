import { describe, expect, it } from 'vitest';

import { exploreSortHref, parseExploreSort, sortExploreRows } from '@/lib/screener-explore-sort';

// A21 escritorio: la tabla de «Explorar acciones» se ordena por columna
// sobre las filas mostradas, con los N/D siempre al final.

const rows = [
  { symbol: 'NVDA', price: 180, changePercent: 2.5, marketCap: 4_400 },
  { symbol: 'AAPL', price: 260, changePercent: -1.2, marketCap: 3_900 },
  { symbol: 'MSFT', price: 510, changePercent: null, marketCap: 3_800 },
  { symbol: 'AMZN', price: 220, changePercent: 0.4, marketCap: null },
];

describe('parseExploreSort', () => {
  it('sin parámetro o con valor desconocido manda el orden del backend', () => {
    expect(parseExploreSort(undefined, undefined)).toBeNull();
    expect(parseExploreSort('volumen', 'asc')).toBeNull();
    expect(parseExploreSort(['precio'], 'asc')).toBeNull();
  });

  it('dirección por defecto desc; asc solo si se pide', () => {
    expect(parseExploreSort('cambio', undefined)).toEqual({ key: 'cambio', dir: 'desc' });
    expect(parseExploreSort('cambio', 'asc')).toEqual({ key: 'cambio', dir: 'asc' });
    expect(parseExploreSort('cambio', 'otra')).toEqual({ key: 'cambio', dir: 'desc' });
  });
});

describe('sortExploreRows', () => {
  it('sin orden devuelve copia en el orden recibido', () => {
    const sorted = sortExploreRows(rows, null);
    expect(sorted.map((r) => r.symbol)).toEqual(['NVDA', 'AAPL', 'MSFT', 'AMZN']);
    expect(sorted).not.toBe(rows);
  });

  it('cambio desc: mayor subida primero y el N/D al final', () => {
    expect(sortExploreRows(rows, { key: 'cambio', dir: 'desc' }).map((r) => r.symbol))
      .toEqual(['NVDA', 'AMZN', 'AAPL', 'MSFT']);
  });

  it('cambio asc: mayor caída primero y el N/D sigue al final', () => {
    expect(sortExploreRows(rows, { key: 'cambio', dir: 'asc' }).map((r) => r.symbol))
      .toEqual(['AAPL', 'AMZN', 'NVDA', 'MSFT']);
  });

  it('valores imposibles son N/D al final, no extremos: precio/cap <= 0 y caída < -100 %', () => {
    const impossible = [
      { symbol: 'CERO', price: 0, changePercent: -150, marketCap: 0 },
      { symbol: 'REAL', price: 10, changePercent: -2, marketCap: 100 },
    ];
    expect(sortExploreRows(impossible, { key: 'precio', dir: 'asc' }).map((r) => r.symbol)).toEqual(['REAL', 'CERO']);
    expect(sortExploreRows(impossible, { key: 'cambio', dir: 'asc' }).map((r) => r.symbol)).toEqual(['REAL', 'CERO']);
    expect(sortExploreRows(impossible, { key: 'cap', dir: 'asc' }).map((r) => r.symbol)).toEqual(['REAL', 'CERO']);
  });

  it('cap desc con N/D al final; ticker asc alfabético', () => {
    expect(sortExploreRows(rows, { key: 'cap', dir: 'desc' }).map((r) => r.symbol))
      .toEqual(['NVDA', 'AAPL', 'MSFT', 'AMZN']);
    expect(sortExploreRows(rows, { key: 'ticker', dir: 'asc' }).map((r) => r.symbol))
      .toEqual(['AAPL', 'AMZN', 'MSFT', 'NVDA']);
  });
});

describe('exploreSortHref', () => {
  it('misma columna alterna; otra empieza en desc salvo ticker', () => {
    expect(exploreSortHref('Energy', { key: 'cambio', dir: 'desc' }, 'cambio'))
      .toBe('/screener?sector=Energy&orden=cambio&dir=asc');
    expect(exploreSortHref('Energy', { key: 'cambio', dir: 'asc' }, 'precio'))
      .toBe('/screener?sector=Energy&orden=precio&dir=desc');
    expect(exploreSortHref('Energy', null, 'ticker'))
      .toBe('/screener?sector=Energy&orden=ticker&dir=asc');
  });
});
