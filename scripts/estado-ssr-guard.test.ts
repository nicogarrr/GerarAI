/**
 * Guard r33 (uso real sin sesión, 2026-12-13): la página pública /estado
 * pintaba en SSR solo «Comprobando…» porque ServiceStatus era cliente y
 * esperaba a montar para hacer fetch, con el motor sano (readiness 7/7).
 * Sin JS —o con JS lento— la página que informa de una caída no
 * informaba de nada. La sonda se espera ahora en el servidor
 * (lib/system/backend-status-probe, misma caché de 15 s que
 * /api/backend-status) y el cliente solo refresca al montar.
 *
 * Ejecutar: node --test scripts/estado-ssr-guard.test.ts
 * (también corre dentro de npm run test:guards por descubrimiento).
 */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const page = readFileSync('app/(public)/estado/page.tsx', 'utf8');
const status = readFileSync('components/support/ServiceStatus.tsx', 'utf8');
const route = readFileSync('app/api/backend-status/route.ts', 'utf8');
const probe = readFileSync('lib/system/backend-status-probe.ts', 'utf8');

test('/estado espera la sonda en servidor y pasa el estado inicial', () => {
  assert.match(page, /getBackendStatusSnapshot\(\)/);
  const component = page.match(/<ServiceStatus\b[^>]*\/>/)?.[0] ?? '';
  assert.match(component, /initialStatus=\{initial\.status\}/);
  assert.match(component, /initialComponents=\{initial\.components\}/);
  assert.match(component, /initialFreshness=\{initial\.freshness\}/);
  assert.match(component, /initialHistory=\{initial\.history\}/);
  assert.doesNotMatch(page, /<ServiceStatus \/>/);
});

test('ServiceStatus nace con el estado del servidor, no en «Comprobando…»', () => {
  assert.match(status, /useState<Status>\(initialStatus \?\? 'loading'\)/);
  assert.match(status, /initialComponents/);
  // El refresco al montar sigue existiendo (estado fresco tras el SSR)…
  assert.match(status, /fetch\('\/api\/backend-status'/);
  // …y un refresco fallido NUNCA conserva un «Operativo» anterior que ya
  // no se ha podido confirmar (2026-12-14: /estado decía Operativo con
  // el backend en 502). 5xx sin contrato = caído; sin red = desconocido.
  assert.match(status, /res\.status >= 500/);
  assert.match(status, /setStatus\('down'\)/);
  assert.doesNotMatch(status, /!initialStatus\) setStatus/);
  // Solo el tipo cruza al cliente: la sonda (env del backend) no se
  // importa como valor en un componente cliente.
  assert.match(status, /import type \{/);
});

test('ruta y página comparten sonda y caché; el contrato HTTP no cambia', () => {
  assert.match(probe, /cachedPublicProbe\('backend-status', probeBackend, BACKEND_STATUS_CACHE_MS\)/);
  assert.match(probe, /VERSION_PATTERN/);
  assert.match(route, /getBackendStatusProbe\(\)/);
  assert.match(route, /'Cache-Control': 'no-store'/);
  assert.match(route, /export const dynamic = 'force-dynamic'/);
});

test('la sonda cruza health + readiness y agrega por componente sin fingir ok', () => {
  assert.match(probe, /\/api\/health/);
  assert.match(probe, /\/health\/ready/);
  assert.match(probe, /components/);
  // Health ok con readiness ilegible o un componente no-ok = degraded.
  assert.match(probe, /reason: 'readiness'/);
  assert.match(probe, /ready\.failing/);
});
