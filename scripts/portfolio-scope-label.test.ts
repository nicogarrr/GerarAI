import assert from 'node:assert/strict';
import test from 'node:test';
// @ts-expect-error TS5097: node requires an explicit extension.
import { portfolioScopeLabel } from '../lib/portfolio-scope.ts';

test('ámbito declarado: todos los valores del backend se humanizan', () => {
  assert.equal(
    portfolioScopeLabel({ positions: 'all_tenant', cash: 'account_included' }),
    'Todas tus posiciones · caja incluida',
  );
  assert.equal(
    portfolioScopeLabel({ positions: 'default_portfolio', cash: 'excluded' }),
    'Cartera predeterminada · sin caja',
  );
  assert.equal(
    portfolioScopeLabel({ positions: 'all_tenant', cash: 'excluded' }, 'en'),
    'All your positions · cash excluded',
  );
});

test('ámbito desconocido: se omite, nunca se pinta el enum crudo', () => {
  assert.equal(portfolioScopeLabel({ positions: 'nuevo_ambito', cash: 'otra_caja' }), null);
  assert.equal(portfolioScopeLabel(null), null);
  assert.equal(portfolioScopeLabel(undefined), null);
});

test('cada campo solo declara su propio ámbito, nunca una clave ajena', () => {
  assert.equal(portfolioScopeLabel({ positions: 'excluded', cash: 'all_tenant' }), null);
  assert.equal(portfolioScopeLabel({ positions: 'constructor', cash: 'toString' }), null);
  assert.equal(portfolioScopeLabel({ positions: 'unknown', cash: ' excluded ' }, 'en'), 'cash excluded');
  assert.equal(portfolioScopeLabel({ positions: ' default_portfolio ', cash: true }), 'Cartera predeterminada');
});
