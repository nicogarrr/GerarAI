import test from 'node:test';
import assert from 'node:assert/strict';
// @ts-expect-error TS5097: ejecución directa con Node.
import { buildFairValueHistory } from '../lib/research/fair-value-history.ts';

const version = (overrides: Record<string, unknown>) => ({
  version: 1,
  status: 'published',
  created_at: '2026-01-15T10:00:00Z',
  expected_value: '100',
  bear_value: '80',
  base_value: '100',
  bull_value: '120',
  current_price: '80',
  valuation_basis: { adr_ratio: null, listed_share_values: null },
  ...overrides,
});

test('solo versiones publicadas, de la más reciente a la más antigua, con cambio y margen', () => {
  const points = buildFairValueHistory([
    version({ version: 1, expected_value: '100', current_price: '80' }),
    version({ version: 3, status: 'draft', expected_value: '999' }),
    version({ version: 2, expected_value: '110', current_price: '99' }),
  ]);
  assert.deepEqual(points.map((point) => point.version), [2, 1]);
  assert.equal(points[0]?.value, 110);
  assert.ok(Math.abs((points[0]?.change ?? 0) - 0.1) < 1e-9);
  assert.ok(Math.abs((points[0]?.margin ?? 0) - 0.1) < 1e-9);
  assert.equal(points[1]?.change, null);
});

test('una versión sin valor publicable es N/D y rompe el cambio, no se rellena', () => {
  const points = buildFairValueHistory([
    version({ version: 1, expected_value: '100' }),
    version({ version: 2, expected_value: null }),
    version({ version: 3, expected_value: '120' }),
  ]);
  assert.equal(points[1]?.value, null);
  assert.equal(points[0]?.change, null);
  assert.equal(points[1]?.margin, null);
});

test('usa los valores listados de cada versión y no calcula margen sin base verificable', () => {
  const listed = buildFairValueHistory([
    version({
      version: 2,
      expected_value: '50',
      current_price: '90',
      valuation_basis: {
        adr_ratio: 2,
        listed_share_values: { bear: 80, base: 100, bull: 120, expected: 100 },
      },
    }),
  ]);
  assert.equal(listed[0]?.value, 100);
  assert.ok(Math.abs((listed[0]?.margin ?? 0) - 0.1) < 1e-9);
  assert.match(listed[0]?.basisLabel ?? '', /por ADR/);

  const unverified = buildFairValueHistory([
    version({ version: 1, valuation_basis: null }),
  ]);
  assert.equal(unverified[0]?.value, 100);
  assert.equal(unverified[0]?.margin, null);
  assert.match(unverified[0]?.basisLabel ?? '', /no verificada/);
});

test('margen fuera de la banda 0,2x-5x no se publica; el valor sí', () => {
  const points = buildFairValueHistory([
    version({ version: 2, expected_value: '11', current_price: '100' }),
    version({ version: 1, expected_value: '2700', current_price: '100' }),
  ]);
  assert.equal(points[0]?.value, 11);
  assert.equal(points[0]?.margin, null);
  assert.equal(points[1]?.value, 2700);
  assert.equal(points[1]?.margin, null);
});
