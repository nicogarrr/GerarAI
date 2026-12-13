import assert from 'node:assert/strict';
import test from 'node:test';
import { checkUserFlows } from './check-user-flows-report.mjs';

function fixture() {
  const specs = ['es-desktop', 'es-mobile', 'en-desktop', 'en-mobile'].map(id => ({
    title: id, tags: [`watchlist-${id}`],
    tests: [{ status: 'expected', expectedStatus: 'passed', results: [{ status: 'passed' }] }],
  }));
  return {
    errors: [], stats: { expected: 4, skipped: 0, unexpected: 0, flaky: 0 },
    suites: [{ suites: [{ specs }] }],
  };
}

test('reconoce ambas pantallas e idiomas en suites anidadas', () => {
  assert.equal(checkUserFlows(fixture()), 4);
});

test('un listado, un informe vacío o un resumen incompleto no certifican una ejecución', () => {
  const report = fixture();
  assert.throws(() => checkUserFlows({ ...report, suites: [] }));
  assert.throws(() => checkUserFlows({ ...report, errors: [{ message: 'setup failed' }] }));
  assert.throws(() => checkUserFlows({ ...report, stats: { ...report.stats, expected: 5 } }));
  report.suites[0].suites[0].specs[0].tests[0].results = [];
  assert.throws(() => checkUserFlows(report));
});

test('dos pases de escritorio no sustituyen al móvil inglés', () => {
  const report = fixture();
  report.suites[0].suites[0].specs[3].tags = ['watchlist-en-desktop'];
  assert.throws(() => checkUserFlows(report), /watchlist-en-mobile/);
});

for (const status of ['skipped', 'unexpected', 'flaky']) {
  test(`un caso ${status} impide el verde`, () => {
    const report = fixture();
    report.suites[0].suites[0].specs[0].tests[0].status = status;
    assert.throws(() => checkUserFlows(report));
  });
}
