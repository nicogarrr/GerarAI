import test from 'node:test';
import assert from 'node:assert/strict';

// @ts-expect-error TS5097: node --experimental-strip-types necesita la extensión.
import { deriveScreenRunState, normalizeScreenRunQuery, screenFormKey } from '../lib/screener-run-state.ts';

// Auditorías 9/10/11: el chip ROIC (`?left=roic&operator=%3E%3D`) dejaba el
// formulario vacío con el error «El filtro no se ejecutó». Métrica sola es
// prefill, no intento.
test('screeners: métrica sola (chip del catálogo) es prefill, sin aviso ni corrida', () => {
  assert.deepEqual(deriveScreenRunState({ left: 'roic', operator: '>=' }), {
    attemptedRun: false,
    incompleteRun: false,
    isPrefill: true,
  });
});

test('screeners: criterio completo intenta correr; sin valor es incompleto', () => {
  assert.deepEqual(deriveScreenRunState({ left: 'roic', operator: '>=', right: '10' }), {
    attemptedRun: true,
    incompleteRun: false,
    isPrefill: false,
  });
  // `right=` vacío es un envío del formulario, no un chip: sigue siendo
  // intento incompleto (aviso ámbar, sin correr).
  assert.deepEqual(deriveScreenRunState({ left: 'roic', operator: '>=', right: '' }), {
    attemptedRun: true,
    incompleteRun: true,
    isPrefill: false,
  });
  // Solo ranking, o solo valor, no puede correr: intento incompleto.
  assert.deepEqual(deriveScreenRunState({ ranking: 'roic' }).incompleteRun, true);
  assert.deepEqual(deriveScreenRunState({ right: '10' }).incompleteRun, true);
});

test('screeners: sin parámetros no hay intento ni prefill', () => {
  assert.deepEqual(deriveScreenRunState({}), {
    attemptedRun: false,
    incompleteRun: false,
    isPrefill: false,
  });
});


test('screeners: delimiting characters cannot collide in the full form key', () => {
  assert.notEqual(screenFormKey({ left: 'a|b', operator: 'c' }), screenFormKey({ left: 'a', operator: 'b|c' }));
  assert.notEqual(screenFormKey({ left: 'roic', ranking: 'rank' }), screenFormKey({ left: 'roic' }));
});

test('screeners: never pick a scalar from a repeated filter key', () => {
  assert.deepEqual(normalizeScreenRunQuery({ left: ['roic', 'roic'], right: ' 10 ', pagina: ['1', '2'] }), {
    query: { right: '10' }, duplicateFilter: true,
  });
});
