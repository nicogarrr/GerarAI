import { describe, expect, it } from 'vitest';

import { filterCompanyRows } from '@/lib/screener-table-search';
import {
  deriveScreenRunState,
  normalizeScreenRunQuery,
  screenFormKey,
} from '@/lib/screener-run-state';

// Buscador dentro de la tabla «Empresas» (?q=) y universo Seguimiento
// (?universo=watchlist) que no se pierde entre URL, formulario y guardado.

const rows = [
  { symbol: 'SAN', name: 'Banco Santander' },
  { symbol: 'ITX', name: 'Inditex' },
  { symbol: 'TEF', name: 'Telefónica' },
];

describe('filterCompanyRows', () => {
  it('sin búsqueda devuelve todas las filas cargadas', () => {
    expect(filterCompanyRows(rows, '')).toHaveLength(3);
    expect(filterCompanyRows(rows, '   ')).toHaveLength(3);
  });

  it('busca por ticker y por nombre sin acentos ni mayúsculas', () => {
    expect(filterCompanyRows(rows, 'san').map((r) => r.symbol)).toEqual(['SAN']);
    expect(filterCompanyRows(rows, 'telefonica').map((r) => r.symbol)).toEqual(['TEF']);
    expect(filterCompanyRows(rows, 'INDITEX').map((r) => r.symbol)).toEqual(['ITX']);
  });

  it('cada palabra debe aparecer y sin coincidencia devuelve vacío', () => {
    expect(filterCompanyRows(rows, 'banco sant').map((r) => r.symbol)).toEqual(['SAN']);
    expect(filterCompanyRows(rows, 'banco inditex')).toEqual([]);
    expect(filterCompanyRows(rows, 'zzz')).toEqual([]);
  });
});

describe('universo en la query del screener', () => {
  it('normalizeScreenRunQuery conserva universo y detecta duplicados', () => {
    const { query, duplicateFilter } = normalizeScreenRunQuery({
      left: 'roic',
      operator: '>=',
      right: '0.1',
      universo: 'watchlist',
    });
    expect(query.universo).toBe('watchlist');
    expect(duplicateFilter).toBe(false);
    expect(
      normalizeScreenRunQuery({ universo: ['watchlist', 'all'] }).duplicateFilter,
    ).toBe(true);
  });

  it('universo forma parte de la clave del formulario', () => {
    expect(screenFormKey({ left: 'roic', universo: 'watchlist' })).not.toBe(
      screenFormKey({ left: 'roic', universo: 'all' }),
    );
  });

  it('solo universo no ejecuta ni avisa; con criterio completo sí', () => {
    expect(deriveScreenRunState({ universo: 'watchlist' })).toEqual({
      attemptedRun: false,
      incompleteRun: false,
      isPrefill: false,
    });
    expect(
      deriveScreenRunState({ left: 'roic', right: '0.1', universo: 'watchlist' })
        .attemptedRun,
    ).toBe(true);
  });
});
