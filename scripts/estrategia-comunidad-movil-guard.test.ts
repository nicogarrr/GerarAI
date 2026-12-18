import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
// @ts-expect-error TS5097: node --experimental-strip-types necesita la extensión.
import { createTranslator } from '../lib/i18n/translate.ts';

const source = (p: string) => readFileSync(p, 'utf8');

// Estrategia + Comunidad + barra inferior en movil (2026-12-14): la pagina
// no se titula «auditadas» mientras declara que no hay auditoria (falta la
// serie DTB3; no se inventa ninguna rentabilidad comparable), los vacios
// dicen que falta y cual es la siguiente accion sin enlaces flotantes, y la
// barra inferior no enciende una pestaña falsa fuera de las cinco.
test('Estrategia no se titula auditadas sin auditoria y el vacio es util', () => {
  const es = JSON.parse(source('lib/i18n/messages/es/propicks.json')).audit;
  assert.doesNotMatch(es.title, /auditad/i);
  // El símbolo llega del panel, no es un literal fijo del diccionario.
  const t = createTranslator('es');
  for (const series of ['DTB3', 'GLD, DTB3', 'GLD']) {
    const message = t('propicks.audit.emptyMissing', { series });
    assert.ok(message.includes(series));
    assert.equal(message.includes('DTB3'), series.includes('DTB3'));
  }
  const page = source('app/(root)/propicks/estrategias/page.tsx');
  assert.match(page, /<HubChildren hubHref="\/propicks\/estrategias" compact \/>/);
  assert.match(page, /data-testid="audit-empty"/);
  // Que aparecera cuando exista la auditoria + una sola accion en chip.
  assert.match(page, /propicks\.audit\.emptyHint/);
  assert.match(page, /min-h-11 w-full[^"]*rounded-lg border[^"]*\/propicks\?tab=backtest|href="\/propicks\?tab=backtest"/);
  // Tabla comparativa: solo escritorio (hidden sm:block); en móvil hay lista
  // de tarjetas. Las celdas no se parten.
  assert.match(page, /hidden sm:block[\s\S]{0,250}tabular-nums/);
  assert.match(page, /whitespace-nowrap py-1\.5/);
});

test('Comunidad vacia: (i) unica, siguiente accion y salto al foro sin flotar', () => {
  const page = source('app/(root)/comunidad/page.tsx');
  // La descripcion va tras la (i) del titulo, no como parrafo en linea.
  assert.doesNotMatch(page, /descriptionMode="inline"/);
  assert.doesNotMatch(page, /HubChildren/); // sin subnav duplicada del lateral
  // Pueblo vacio con accion concreta (username / watchlist / descubrir).
  assert.match(page, /data-testid="community-quiet-actions"/);
  // La acción vacía vigente es el salto al screener (la de username se retiró
  // con la reconstrucción del hub; recuperarla o no es decisión de UX).
  assert.match(page, /nav\.screener/);
  assert.match(page, /ACTION_CHIP/);
  const jump = source('components/research/CommunityHubJump.tsx');
  assert.match(jump, /flex flex-col gap-2 sm:flex-row/);
  assert.doesNotMatch(jump, /w-64/);
});

test('barra inferior: ninguna pestaña falsa fuera de las cinco', () => {
  const constants = source('lib/constants.ts');
  assert.doesNotMatch(constants, /MOBILE_TAB_FOR_HUB/);
  const bottomNav = source('components/layout/BottomNav.tsx');
  assert.match(bottomNav, /ninguna va activa, nunca una falsa/);
  // Sin ambar en estas superficies.
  for (const src of [
    source('app/(root)/propicks/estrategias/page.tsx'),
    source('app/(root)/comunidad/page.tsx'),
    bottomNav,
  ]) assert.doesNotMatch(src, /amber/);
});

test('DTB3 se ingiere a diario sin clave y el vacio va antes que objetivos', () => {
  // Causa raiz del «falta DTB3» con los 8 ETF presentes: la serie solo
  // entraba si alguien encolaba a mano el actor con clave BYOK. Ahora hay
  // actor diario propio (FRED publico) programado con enqueue_once.
  const scheduler = source('data-engine/app/workers/scheduler.py');
  assert.match(scheduler, /job_id="dtb3_benchmark_daily"/);
  assert.match(scheduler, /partial\(enqueue_once, ingest_dtb3_daily\)/);
  const ingest = source('data-engine/app/services/benchmark_etf_ingest.py');
  assert.match(ingest, /def ingest_dtb3\(/);
  // Sin veredictos, el vacio explicativo precede al panel de objetivos en
  // el render (en movil era la primera pantalla y parecia pagina vacia).
  const page = source('app/(root)/propicks/estrategias/page.tsx');
  assert.ok(page.indexOf('{auditEmpty}') < page.indexOf('<FinancialGoalsPanel />'));
  // Objetivos cargando no es objetivos vacios.
  const goals = source('components/research/FinancialGoalsPanel.tsx');
  assert.match(goals, /data-testid="goals-loading"/);
  // Comunidad sin debate: foros reales de tus seguidas a un toque.
  const comunidad = source('app/(root)/comunidad/page.tsx');
  assert.match(comunidad, /data-testid="community-quiet-forum-link"/);
});
