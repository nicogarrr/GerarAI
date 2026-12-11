import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

// Perf (31-oct-2026, medido en prod a 390px): /screeners tardaba 15,5 s de LCP
// porque el page hacía await de workspace + cobertura antes de pintar nada.
// La cabecera debe quedar fuera de los <Suspense> y las dos peticiones se
// disparan en paralelo.
const src = readFileSync('components/screeners/ScreenersWorkspace.tsx', 'utf8') + JSON.stringify(JSON.parse(readFileSync('lib/i18n/messages/es/screener.json', 'utf8')).screens);

test('la cabecera pinta en el primer chunk (antes de cualquier Suspense)', () => {
  assert.ok(src.indexOf('<header') < src.indexOf('<Suspense', src.indexOf('<header')), 'el header debe renderizarse antes del primer Suspense');
});

test('workspace y cobertura se piden en paralelo dentro de una sección en Suspense', () => {
  assert.match(src, /const workspacePromise = getScreenerWorkspace\(\);/);
  assert.match(src, /const coveragePromise = getScreenerMetricCoverage\(\);/);
  assert.ok(src.indexOf('const coveragePromise') < src.indexOf('await workspacePromise'));
  assert.match(src, /<WorkspaceSections[^>]+workspacePromise=\{workspacePromise\}/);
  assert.match(src, /await coveragePromise;/);
  assert.match(src, /<Suspense\s+fallback=\{[\s\S]*?skeleton=\{<ScreenersBodySkeleton \/>\}/);
});

test('los resultados ad-hoc llegan por streaming solo cuando hay ejecución intentada', () => {
  // CLS medido 0,271 con fallback={null} (rig qa-screeners-run-cls, 390px):
  // la tabla se insertaba encima del cuerpo. El fallback debe ser un skeleton
  // con altura representativa, nunca null.
  assert.match(src, /\{run \? \(\s*<Suspense\s+key=\{filterKey\}\s+fallback=\{[\s\S]*?skeleton=\{<ResultsSectionSkeleton \/>\}/);
  assert.doesNotMatch(src, /<Suspense fallback=\{null\}>\s*\n\s*<ResultsSection/);
  assert.match(src, /import \{ ResultsSectionSkeleton, ScreenersBodySkeleton \} from/);
});
