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

test('search: prefijos, nombres y coincidencias parciales conservan el orden anterior', () => {
  const input = [stock('SAN', 'US test issuer'), stock('SAN.MC', 'Banco Santander'), stock('NVDA', 'NVIDIA Corp')];
  for (const query of ['SA', 'NDER', 'Santander', 'Banco Santander', 'NVIDIA', '']) {
    assert.deepEqual(rankSearchResults(query, input), input);
  }
  assert.deepEqual(rankSearchResults('SAN.MC', input), [input[1], input[0], input[2]]);
});
