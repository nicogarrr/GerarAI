/** node --test scripts/value-scorecard-coverage.test.mjs */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync, spawnSync } from 'node:child_process';
import { mkdtempSync, readFileSync, writeFileSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';

const script = new URL('./value-scorecard.mjs', import.meta.url).pathname;
const base = JSON.parse(readFileSync(new URL('../docs/value/metrics-2026-12-02.json', import.meta.url), 'utf8'));

function scorecard(metrics) {
  const dir = mkdtempSync(path.join(os.tmpdir(), 'value-coverage-'));
  const file = path.join(dir, 'metrics-2026-12-03.json');
  writeFileSync(file, JSON.stringify(metrics));
  return JSON.parse(execFileSync(process.execPath, [script, '--metrics', file, '--json'], { encoding: 'utf8' }));
}

function scorecardError(metrics) {
  const dir = mkdtempSync(path.join(os.tmpdir(), 'value-coverage-'));
  const file = path.join(dir, 'metrics-2026-12-03.json');
  writeFileSync(file, JSON.stringify(metrics));
  return spawnSync(process.execPath, [script, '--metrics', file], { encoding: 'utf8' });
}

function scorecardText(metrics) {
  const dir = mkdtempSync(path.join(os.tmpdir(), 'value-coverage-'));
  const file = path.join(dir, 'metrics-2026-12-03.json');
  writeFileSync(file, JSON.stringify(metrics));
  return execFileSync(process.execPath, [script, '--metrics', file], { encoding: 'utf8' });
}

describe('cobertura propia del scorecard (README 3.1)', () => {
  it('bloque tenant valido: porcentaje redondeado a un decimal', () => {
    const m = structuredClone(base);
    m.tenant.owner = { holdings_total: 7, holdings_with_published_thesis: 1, holdings_with_decision_fields: 1 };
    const out = scorecard(m);
    assert.equal(out.user_coverage_pct.owner, 14.3);
    assert.equal(out.user_decision_coverage_pct.owner, 14.3);
  });

  it('sin valores (holdings_total 0) es "sin medir" (null), nunca 0 inventado', () => {
    const m = structuredClone(base);
    m.tenant.owner = { holdings_total: 0, holdings_with_published_thesis: 0, holdings_with_decision_fields: 0 };
    const out = scorecard(m);
    assert.equal(out.user_coverage_pct.owner, null);
    assert.equal(out.user_decision_coverage_pct.owner, null);
  });

  it('campos ausentes tambien son "sin medir", no 0', () => {
    const m = structuredClone(base);
    delete m.tenant.owner;
    delete m.tenant.new_user;
    const out = scorecard(m);
    assert.equal(out.user_coverage_pct.owner, null);
    assert.equal(out.user_coverage_pct.new_user, null);
  });

  it('con tesis > total es dato corrupto: falla en voz alta', () => {
    const m = structuredClone(base);
    m.tenant.owner = { holdings_total: 3, holdings_with_published_thesis: 4 };
    const res = scorecardError(m);
    assert.notEqual(res.status, 0);
    assert.match(res.stderr, /cobertura propia inválida/);
  });

  it('con tesis negativa tambien falla en voz alta', () => {
    const m = structuredClone(base);
    m.tenant.new_user = { holdings_total: 3, holdings_with_published_thesis: -1 };
    const res = scorecardError(m);
    assert.notEqual(res.status, 0);
    assert.match(res.stderr, /cobertura propia inválida/);
  });

  it('decision propia con mas campos que valores falla con su propio mensaje', () => {
    const m = structuredClone(base);
    m.tenant.owner = { holdings_total: 5, holdings_with_published_thesis: 2, holdings_with_decision_fields: 6 };
    const res = scorecardError(m);
    assert.notEqual(res.status, 0);
    assert.match(res.stderr, /decisión propia inválida/);
  });

  it('cubierto == total es 100.0, no un dato invalido (mata el mutante > -> >=)', () => {
    const m = structuredClone(base);
    m.tenant.owner = { holdings_total: 4, holdings_with_published_thesis: 4, holdings_with_decision_fields: 4 };
    m.tenant.new_user = { holdings_total: 2, holdings_with_published_thesis: 2, holdings_with_decision_fields: 2 };
    const out = scorecard(m);
    assert.equal(out.user_coverage_pct.owner, 100);
    assert.equal(out.user_decision_coverage_pct.owner, 100);
    assert.equal(out.user_coverage_pct.new_user, 100);
    assert.equal(out.user_decision_coverage_pct.new_user, 100);
  });

  it('decision propia negativa falla en voz alta con su mensaje', () => {
    const m = structuredClone(base);
    m.tenant.owner = { holdings_total: 5, holdings_with_published_thesis: 2, holdings_with_decision_fields: -1 };
    const res = scorecardError(m);
    assert.notEqual(res.status, 0);
    assert.match(res.stderr, /decisión propia inválida/);
  });

  it('total 0 se imprime "sin medir", no "NaN %" (mata total<=0 -> <0; el JSON no distingue NaN de null)', () => {
    const m = structuredClone(base);
    m.tenant.owner = { holdings_total: 0, holdings_with_published_thesis: 0, holdings_with_decision_fields: 0 };
    const text = scorecardText(m);
    const line = text.split('\n').find((l) => l.includes('cobertura propia') && l.includes('tenant principal'));
    assert.match(line, /sin medir/);
    assert.doesNotMatch(text, /NaN %/);
  });

  it('campos como strings ("3") son "sin medir": el mutante que quita isFinite los convertiria en 33.3 %', () => {
    const m = structuredClone(base);
    m.tenant.owner = { holdings_total: '3', holdings_with_published_thesis: '1', holdings_with_decision_fields: '1' };
    const text = scorecardText(m);
    const line = text.split('\n').find((l) => l.includes('cobertura propia') && l.includes('tenant principal'));
    assert.match(line, /sin medir/);
    assert.doesNotMatch(line, /33\.3 %/);
  });

  it('decision propia no puede superar lo publicado si el dato es coherente, pero no se asume: solo se valida contra el total', () => {
    const m = structuredClone(base);
    // decision <= published no se exige (son mediciones independientes); <= total si.
    m.tenant.owner = { holdings_total: 5, holdings_with_published_thesis: 1, holdings_with_decision_fields: 3 };
    const out = scorecard(m);
    assert.equal(out.user_coverage_pct.owner, 20);
    assert.equal(out.user_decision_coverage_pct.owner, 60);
  });
});
