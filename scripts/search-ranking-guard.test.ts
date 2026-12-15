import test from 'node:test';
import assert from 'node:assert/strict';

// @ts-expect-error TS5097: node --experimental-strip-types necesita la extensión.
import { rankSearchResults } from '../lib/search/rank-search-results.ts';

const stock = (symbol: string, name: string) => ({ symbol, name });

// Auditorías 9/10/11: con «NVDA» el proveedor devolvía primero AAPL, MSFT,
// GOOGL y AMZN y NVDA en 5.º lugar. El ticker exacto manda.
test('search: el ticker exacto va primero aunque el proveedor lo devuelva 5.º', () => {
  const input = [
    stock('AAPL', 'Apple Inc'),
    stock('MSFT', 'Microsoft Corp'),
    stock('GOOGL', 'Alphabet Inc'),
    stock('AMZN', 'Amazon.com Inc'),
    stock('NVDA', 'NVIDIA Corp'),
  ];
  assert.deepEqual(
    rankSearchResults('NVDA', input).map((s) => s.symbol),
    ['NVDA', 'AAPL', 'MSFT', 'GOOGL', 'AMZN'],
  );
  // Minúsculas y espacios: la misma consulta, el mismo orden.
  assert.equal(rankSearchResults('  nvda ', input)[0].symbol, 'NVDA');
});

test('search: relevancia antes del orden de fuente, estable en los empates', () => {
  const input = [stock('SAN', 'US test issuer'), stock('SAN.MC', 'Banco Santander'), stock('NVDA', 'NVIDIA Corp')];
  for (const query of ['SA', '', 'zzzq', 'SAN']) assert.deepEqual(rankSearchResults(query, input), input);
  for (const query of ['NDER', 'Santander', 'Banco Santander', 'SAN.MC']) {
    assert.deepEqual(rankSearchResults(query, input), [input[1], input[0], input[2]]);
  }
  assert.deepEqual(rankSearchResults('NVIDIA', input), [input[2], input[0], input[1]]);
  const tied = [stock('ZZZ', 'Alfa Banco'), stock('AAA', 'Beta Banco')];
  assert.deepEqual(rankSearchResults('Banco', tied), tied);
});
