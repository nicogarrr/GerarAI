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
 *  5. Sin depender de workflows: package.json expone gate:design/gate:a11y/
 *     gate:visual/gate:backup sin `|| true`, y el hook pre-push corre el
 *     subconjunto de diseno/a11y cuando el push toca UI (bloquea el push).
 *  6. Backup validado antes de desplegar: scripts/deploy.sh y
 *     scripts/ops/blue-green-frontend.sh ejecutan check-backup-freshness.sh
 *     en preflight y abortan si falla (escape solo GERARAI_SKIP_BACKUP_GATE=1,
 *     impreso en el log). Un backup caducado no puede ser un aviso que el
 *     deploy se salta de largo.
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

test('package.json: gates a11y/visual/backup/design existen y no son avisos (sin || true)', () => {
  const pkg = JSON.parse(read('package.json'));
  const { scripts } = pkg;
  assert.match(scripts['gate:a11y'] ?? '', /^E2E_UI_RUN=1 playwright test .*a11y-routes-axe\.spec\.ts.*a11y-app-axe\.spec\.ts.*a11y-public-axe\.spec\.ts/);
  assert.equal(scripts['gate:visual'], 'node scripts/visual-regression-gate.mjs reg-out/report.json');
  assert.equal(scripts['gate:backup'], 'bash scripts/ops/check-backup-freshness.sh');
  assert.match(scripts['gate:design'] ?? '', /--test .*a11y-visual-gates-guard\.test\.mjs/);
  assert.match(scripts['gate:design'] ?? '', /text-contrast-token-guard\.test\.ts/);
  for (const name of ['gate:a11y', 'gate:visual', 'gate:backup', 'gate:design']) {
    assert.doesNotMatch(scripts[name], /\|\|\s*true/, `${name} no puede terminar en || true`);
  }
});

test('pre-push: tocar UI corre el gate de diseno/a11y y bloquea (rc=1), sin skip por entorno', () => {
  const hook = read('.githooks/pre-push');
  assert.match(hook, /app\/\*\|components\/\*\/\*\.css|app\/\*\|components\/\*\|.*\.css/);
  assert.match(hook, /ui_count/);
  const gate = hook.slice(hook.indexOf('gate de accesibilidad/diseno'));
  assert.match(gate, /node --experimental-strip-types --test .*a11y-visual-gates-guard\.test\.mjs/);
  assert.match(gate, /\|\| rc=1/, 'el gate de diseno tiene que tumbar el push');
  assert.doesNotMatch(hook, /SKIP_UI|SKIP_A11Y|SKIP_DESIGN/, 'sin variable de entorno que apague el gate');
});

test('deploy: el gate de backup aborta antes de tocar contenedores/alias', () => {
  const deploy = read('scripts/deploy.sh');
  const gateAt = deploy.indexOf('check-backup-freshness.sh');
  assert.ok(gateAt > -1, 'deploy.sh no valida el backup');
  assert.ok(gateAt < deploy.indexOf('up -d'), 'el gate de backup va antes de compose up');
  assert.match(deploy, /GERARAI_SKIP_BACKUP_GATE/);
  assert.doesNotMatch(deploy.slice(gateAt - 200, gateAt + 200), /check-backup-freshness\.sh.*\|\|\s*true/);

  const blueGreen = read('scripts/ops/blue-green-frontend.sh');
  const bgGateAt = blueGreen.indexOf('check-backup-freshness.sh');
  assert.ok(bgGateAt > -1, 'blue-green no valida el backup');
  assert.ok(bgGateAt < blueGreen.indexOf('build frontend-oracle'), 'el gate va en preflight, antes del build');
  assert.ok(bgGateAt < blueGreen.indexOf('network connect --alias'), 'el gate va antes del swap de alias');
  assert.match(blueGreen, /GERARAI_SKIP_BACKUP_GATE/);
  assert.doesNotMatch(blueGreen.slice(bgGateAt - 200, bgGateAt + 200), /check-backup-freshness\.sh.*\|\|\s*true/);
});
