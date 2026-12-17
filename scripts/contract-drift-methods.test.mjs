import assert from 'node:assert/strict';
import { mkdtempSync, mkdirSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { scanContract } from './contract-drift.mjs';

function scanFixture(source, paths) {
  const root = mkdtempSync(join(tmpdir(), 'contract-methods-'));
  try {
    mkdirSync(join(root, 'lib'));
    mkdirSync(join(root, 'data-engine'));
    writeFileSync(join(root, 'lib', 'client.ts'), `
      declare function researchRequest<T>(path: string, init?: {method?: string}): Promise<T>;
      declare const following: boolean;
      ${source}
    `);
    writeFileSync(join(root, 'data-engine', 'openapi.json'), JSON.stringify({ paths }));
    return scanContract({ root });
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
}

const followCall = "researchRequest<{ok: boolean}>('/api/fixture/follow', { method: following ? ('DELETE') : 'POST' });";
const followPath = '/api/fixture/follow';

test('checks both literal conditional methods without guessing GET', () => {
  const result = scanFixture(followCall, { [followPath]: { post: {}, delete: {} } });
  assert.deepEqual(result.findings, []);
  assert.equal(result.stats.calls, 1);
  assert.equal(result.stats.typed, 1);
});

test('reports the concrete conditional branch missing from the spec', () => {
  const result = scanFixture(followCall, { [followPath]: { post: {} } });
  assert.deepEqual(result.findings.map(({kind, endpoint}) => [kind, endpoint]), [
    ['METHOD_NOT_IN_SPEC', 'DELETE /api/fixture/follow'],
  ]);
});

test('reports distinct methods on an absent path and preserves implicit GET', () => {
  const result = scanFixture(`${followCall}\nresearchRequest('/api/fixture/read');`, {
    '/api/fixture/read': { get: {} },
  });
  assert.deepEqual(result.findings.map(({kind, endpoint}) => [kind, endpoint]), [
    ['ENDPOINT_NOT_IN_SPEC', 'DELETE /api/fixture/follow'],
    ['ENDPOINT_NOT_IN_SPEC', 'POST /api/fixture/follow'],
  ]);
  assert.equal(result.stats.unmatchedCount, 1);
});
