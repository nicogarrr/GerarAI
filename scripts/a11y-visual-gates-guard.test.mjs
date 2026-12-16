/**
 * Gates de accesibilidad y visual obligatorios (orden de Nicolas, 2026-12-16:
 * «Activa gates»: ninguna PR que rompa contraste/foco/visual entra hasta
 * arreglarse).
 *
 * Lo que este guard fija, porque cada pieza por separado ya estuvo en modo
 * aviso alguna vez:
 *  1. El barrido axe de pantallas firmadas (e2e/a11y-routes-axe.spec.ts) corre
 *     con solo E2E_UI_RUN=1. Con el flag extra E2E_A11Y_RUN solo corria en el
 *     nocturno a11y-perf.yml y una PR podia romper contraste/foco y entrar.
 *  2. ci.yml mantiene browser-e2e (que corre `npm run test:e2e` con
 *     E2E_UI_RUN=1, o sea incluye ese barrido) dentro del needs del gate
 *     «CI gate (single required check)», y frontend (este bundle) tambien.
 *  3. Lighthouse trata la nota de accesibilidad como error, no aviso.
 *  4. La decision visual (scripts/visual-regression-gate.mjs) es fail-closed:
 *     diff/nueva/borrada sin aprobar tumba, informe ausente o vacio tumba, y
 *     una allowlist caducada tumba (trinquete decreciente).
 *
 * Pendiente fuera de este guard (token sin scope workflow, ver
 * docs/QUALITY_GATES.md): que visual-regression.yml invoque el script de la
 * pieza 4 en vez de terminar en `|| true`, y que la proteccion de main exija
 * el check del gate. Cuando eso aterrice, este guard debe pasar a exigirlo.
 */
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { mkdtempSync, readFileSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { visualGateDecision } from './visual-regression-gate.mjs';

const read = (p) => readFileSync(p, 'utf8');

test('barrido axe firmado: corre con E2E_UI_RUN, sin flag que lo deje solo en el nocturno', () => {
  const spec = read('e2e/a11y-routes-axe.spec.ts');
  assert.doesNotMatch(spec, /E2E_A11Y_RUN/, 'el barrido axe no puede exigir un flag que ci.yml no pone');
  assert.match(spec, /test\.skip\(!process\.env\.E2E_UI_RUN,/);
  assert.match(spec, /expect\(violations, report\)\.toEqual\(\[\]\)/, 'presupuesto 0 serias/criticas, sin expect blando');
});

test('ci.yml: browser-e2e y frontend estan en el needs del gate y corren la suite UI', () => {
  const ci = read('.github/workflows/ci.yml');
  const gateNeeds = ci.slice(ci.indexOf('  gate:'));
  assert.match(gateNeeds, /needs:[\s\S]*?- browser-e2e/);
  assert.match(gateNeeds, /needs:[\s\S]*?- frontend/);
  const browserJob = ci.slice(ci.indexOf('  browser-e2e:'), ci.indexOf('  gate:'));
  assert.match(browserJob, /E2E_UI_RUN: "1"/);
  assert.match(browserJob, /npm run test:e2e/);
  assert.doesNotMatch(browserJob, /continue-on-error: true/, 'browser-e2e no puede ser informativo');
});

test('lighthouse: accesibilidad es error, no aviso', () => {
  const lhci = read('scripts/lhci/lighthouserc.js');
  assert.match(lhci, /'categories:accessibility': \['error', \{ minScore: 0\.95 \}\]/);
  assert.doesNotMatch(lhci, /'categories:accessibility': \['warn'/);
});

const clean = { failedItems: [], newItems: [], deletedItems: [], passedItems: ['home-desktop.png'] };

test('gate visual: informe limpio pasa', () => {
  assert.equal(visualGateDecision(clean, []).ok, true);
});

test('gate visual: diff, captura nueva o borrada sin aprobar bloquean', () => {
  for (const report of [
    { ...clean, failedItems: ['home-desktop.png'], passedItems: [] },
    { ...clean, newItems: ['precios-mobile.png'] },
    { ...clean, deletedItems: ['help-mobile.png'] },
  ]) {
    const decision = visualGateDecision(report, []);
    assert.equal(decision.ok, false, JSON.stringify(report));
    assert.ok(decision.problems.length > 0);
  }
});

test('gate visual: cambio intencionado aprobado en allowlist pasa; allowlist caducada bloquea', () => {
  const report = { ...clean, failedItems: ['home-desktop.png'], passedItems: [] };
  assert.equal(visualGateDecision(report, [{ name: 'home-desktop.png', motivo: 'hero nuevo' }]).ok, true);
  const stale = visualGateDecision(clean, [{ name: 'home-desktop.png', motivo: 'ya no difiere' }]);
  assert.equal(stale.ok, false);
  assert.match(stale.problems.join(' '), /caducada/);
});

test('gate visual: sin informe o informe vacio bloquea (fail-closed)', () => {
  assert.equal(visualGateDecision(null, []).ok, false);
  assert.equal(visualGateDecision({ failedItems: [], newItems: [], deletedItems: [], passedItems: [] }, []).ok, false);
  assert.equal(visualGateDecision({}, []).ok, false);
});

test('gate visual CLI: exit 0 limpio, exit !=0 con diff inducido y con informe ausente', () => {
  const dir = mkdtempSync(path.join(tmpdir(), 'visual-gate-'));
  const cleanPath = path.join(dir, 'clean.json');
  const diffPath = path.join(dir, 'diff.json');
  writeFileSync(cleanPath, JSON.stringify(clean));
  writeFileSync(diffPath, JSON.stringify({ ...clean, failedItems: ['home-desktop.png'], passedItems: [] }));
  const run = (arg) => spawnSync(process.execPath, ['scripts/visual-regression-gate.mjs', arg], { encoding: 'utf8' });
  assert.equal(run(cleanPath).status, 0);
  assert.notEqual(run(diffPath).status, 0);
  assert.notEqual(run(path.join(dir, 'no-existe.json')).status, 0);
});
