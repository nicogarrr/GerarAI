/** node --test scripts/value-series.test.mjs */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, readFileSync, writeFileSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { buildSeries } from './value-series.mjs';

const base = JSON.parse(readFileSync(new URL('../docs/value/metrics-2026-12-01.json', import.meta.url), 'utf8'));

describe('serie del scorecard de valor', () => {
  it('una fila por fecha, orden cronologico y delta contra la anterior', () => {
    const dir = mkdtempSync(path.join(os.tmpdir(), 'value-'));
    const better = structuredClone(base);
    better.as_of = '2026-12-02';
    better.universe.companies_with_visible_thesis = 214;
    better.tenant.first_thesis_generation_seconds = 40;
    writeFileSync(path.join(dir, 'metrics-2026-12-02.json'), JSON.stringify(better));
    writeFileSync(path.join(dir, 'metrics-2026-12-01.json'), JSON.stringify(base));
    writeFileSync(path.join(dir, 'notes.json'), '{}');
    const rows = buildSeries(dir);
    assert.deepEqual(rows.map((r) => r.as_of), ['2026-12-01', '2026-12-02']);
    assert.equal(rows[0].delta, null);
    assert.equal(rows[1].delta.vs, '2026-12-01');
    assert.ok(rows[1].delta.score > 0);
    assert.ok(rows[1].delta.dimensions.cobertura > 0);
    assert.equal(rows[1].delta.dimensions.confianza, 0);
    assert.equal(rows[1].first_thesis_generation_seconds, 40);
  });
});
