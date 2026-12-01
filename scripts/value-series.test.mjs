/** node --test scripts/value-series.test.mjs */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync, spawnSync } from 'node:child_process';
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

  const mk = (dir, date, mutate) => {
    const m = structuredClone(base);
    m.as_of = date;
    mutate?.(m);
    writeFileSync(path.join(dir, `metrics-${date}.json`), JSON.stringify(m));
  };

  it('tres fechas: cada delta es contra la fila inmediatamente anterior y cents_session cambia', () => {
    const dir = mkdtempSync(path.join(os.tmpdir(), 'value3-'));
    mk(dir, '2026-12-01');
    mk(dir, '2026-12-02', (m) => { m.universe.companies_with_visible_thesis = 214; m.universe.companies_with_decision_fields = 214; });
    mk(dir, '2026-12-03', (m) => { m.universe.companies_with_visible_thesis = 214; m.universe.companies_with_decision_fields = 214; });
    const [a, b, c] = buildSeries(dir);
    assert.equal(b.delta.vs, a.as_of);
    assert.equal(c.delta.vs, b.as_of);
    assert.ok(b.delta.cents_session > 0);
    assert.equal(b.delta.cents_session, Number((b.cents_session - a.cents_session).toFixed(2)));
    // c es identico a b: delta contra b es 0, no contra a (prev = rows[i-1]).
    assert.equal(c.delta.score, 0);
    assert.equal(c.delta.cents_session, 0);
  });

  it('--check: 0 si series.json coincide, 1 si esta ausente o desactualizado', () => {
    const dir = mkdtempSync(path.join(os.tmpdir(), 'valuechk-'));
    const script = new URL('./value-series.mjs', import.meta.url).pathname;
    mk(dir, '2026-12-01');
    let r = spawnSync(process.execPath, [script, '--dir', dir, '--check'], { encoding: 'utf8' });
    assert.equal(r.status, 1, 'ausente');
    execFileSync(process.execPath, [script, '--dir', dir]);
    r = spawnSync(process.execPath, [script, '--dir', dir, '--check'], { encoding: 'utf8' });
    assert.equal(r.status, 0);
    mk(dir, '2026-12-02', (m) => { m.universe.companies_with_visible_thesis = 5; });
    r = spawnSync(process.execPath, [script, '--dir', dir, '--check'], { encoding: 'utf8' });
    assert.equal(r.status, 1, 'desactualizado');
    assert.match(r.stderr, /desactualizado/);
  });

  it('cobertura propia: null sin medir, porcentaje con datos, error si es incoherente', () => {
    const dir = mkdtempSync(path.join(os.tmpdir(), 'valuecov-'));
    const scorecard = new URL('./value-scorecard.mjs', import.meta.url).pathname;
    const run = (name, mutate) => {
      const m = structuredClone(base);
      mutate(m);
      const f = path.join(dir, name);
      writeFileSync(f, JSON.stringify(m));
      return spawnSync(process.execPath, [scorecard, '--metrics', f, '--json'], { encoding: 'utf8' });
    };
    let r = run('a.json', () => {});
    assert.deepEqual(JSON.parse(r.stdout).user_coverage_pct, { new_user: null, owner: null });
    r = run('b.json', (m) => {
      m.tenant.new_user = { holdings_total: 8, holdings_with_published_thesis: 2 };
      m.tenant.owner = { holdings_total: 0, holdings_with_published_thesis: 0 };
    });
    assert.deepEqual(JSON.parse(r.stdout).user_coverage_pct, { new_user: 25, owner: null });
    r = run('c.json', (m) => { m.tenant.new_user = { holdings_total: 3, holdings_with_published_thesis: 4 }; });
    assert.notEqual(r.status, 0);
    assert.match(r.stderr, /cobertura propia inválida/);
    // no altera el score
    const base0 = JSON.parse(run('d.json', () => {}).stdout).score;
    const withCov = JSON.parse(run('e.json', (m) => { m.tenant.new_user = { holdings_total: 8, holdings_with_published_thesis: 8 }; }).stdout).score;
    assert.equal(withCov, base0);
  });
});
