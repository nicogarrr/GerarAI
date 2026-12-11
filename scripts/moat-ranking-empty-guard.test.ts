/**
 * Ranking de fosos con tabla vacía sin mensaje y cabeceras pegadas
 * (auditoría 7, hallazgo c): la sección «Con foso evaluado» se renderizaba
 * aunque `evaluated` estuviera vacía (con `not_evaluable` no vacía, como ASTS
 * y RKLB), y la tabla era un `<table>` plano sin clases de separación, así
 * que las cabeceras se pegaban («#EmpresaAgregadoCategorías evaluadas…»).
 * Ahora la sección solo se pinta si hay evaluadas, y la tabla usa las
 * clases de separación del resto de tablas del repo (MoversTable).
 *
 * Ejecucion: node --experimental-strip-types --test scripts/moat-ranking-empty-guard.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const table = readFileSync('components/research/MoatRankingTable.tsx', 'utf8');

describe('moat ranking empty guard', () => {
  it('la sección de evaluados solo se pinta si hay evaluadas', () => {
    assert.match(table, /ranking\.evaluated\.length > 0 \? \(/);
  });

  it('la tabla tiene clases de separación (cabeceras y celdas no se pegan)', () => {
    assert.match(table, /<table className="w-full text-left text-xs sm:text-sm">/);
    assert.match(table, /<thead className="text-xs uppercase text-gray-500">/);
    assert.match(table, /<th className="border-b border-gray-800 px-2 py-2" scope="col">/);
    assert.match(table, /<td className="py-3 px-2 text-right">/);
  });
});
