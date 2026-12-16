/**
 * Guard del preflight de run-guards: sin npm ci / sin git, python3 o bash /
 * con node viejo / con el compacto inglés desactualizado, el bundle
 * dinamico muere guard a guard con ERR_MODULE_NOT_FOUND o «Invalid
 * compact English dictionary» y el parte parece decenas de fallos de
 * producto. El preflight debe decirlo una vez, con el arreglo, y callar
 * si el entorno esta completo (CI: node 22 + npm ci).
 */
import assert from 'node:assert/strict';
import { test } from 'node:test';

import { GUARD_TOOLS, preflightProblems } from './run-guards.mjs';

const ready = {
  nodeVersion: 'v22.14.0',
  declaredDeps: ['typescript', 'react', 'better-auth', 'eslint'],
  depInstalled: () => true,
  toolAvailable: () => true,
  compactError: null,
};

test('entorno completo: sin problemas', () => {
  assert.deepEqual(preflightProblems(ready), []);
  assert.deepEqual(preflightProblems({ ...ready, nodeVersion: 'v24.22.1' }), []);
});

test('sin npm ci: un solo problema accionable, no un fallo por guard', () => {
  const problems = preflightProblems({ ...ready, depInstalled: (name) => name !== 'typescript' && name !== 'react' });
  assert.equal(problems.length, 1);
  assert.match(problems[0], /faltan 2 dependencia\(s\)/);
  assert.match(problems[0], /typescript, react/);
  assert.match(problems[0], /npm ci/);
});

test('node viejo: se nombra la version y el minimo', () => {
  const problems = preflightProblems({ ...ready, nodeVersion: 'v20.19.0' });
  assert.equal(problems.length, 1);
  assert.match(problems[0], /v20\.19\.0/);
  assert.match(problems[0], /Node >= 22/);
});

test('cada herramienta externa que un guard lanza se comprueba', () => {
  assert.deepEqual([...GUARD_TOOLS].sort(), ['bash', 'git', 'python3']);
  for (const missing of GUARD_TOOLS) {
    const problems = preflightProblems({ ...ready, toolAvailable: (tool) => tool !== missing });
    assert.equal(problems.length, 1, missing);
    assert.match(problems[0], new RegExp(`falta \`${missing}\``));
  }
});

test('compacto inglés desactualizado: un solo problema accionable, no 80 crashes', () => {
  const stale = 'i18n: lib/i18n/messages/en.compact.json desactualizado (áreas: knowledge, research); regenera con `node scripts/i18n-compact-en.mjs` (nunca a mano).';
  const problems = preflightProblems({ ...ready, compactError: stale });
  assert.equal(problems.length, 1);
  assert.match(problems[0], /en\.compact\.json desactualizado/);
  assert.match(problems[0], /node scripts\/i18n-compact-en\.mjs/);
  assert.match(problems[0], /Invalid compact English dictionary/);
});

test('varios problemas a la vez se listan todos (no se para en el primero)', () => {
  const problems = preflightProblems({
    nodeVersion: 'v18.0.0',
    declaredDeps: ['typescript'],
    depInstalled: () => false,
    toolAvailable: () => false,
  });
  assert.equal(problems.length, 2 + GUARD_TOOLS.length);
});
