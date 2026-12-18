/**
 * Guard esqueleto de Comunidad: ninguna seccion espera en serie a
 * lecturas que no necesita, y ningun esqueleto se queda sin plazo.
 *
 * - Alertas (30 s en frio) se solapa con el agregado del foro: el hub
 *   solo necesita los tickers de la watchlist para pedirlo.
 * - Los foros de cartera del estado tranquilo entran en su propio
 *   Suspense: la cartera no es una tercera fase que bloquee la seccion.
 * - Las notificaciones de tesis no bloquean el feed.
 * - Las lecturas de comunidad no reintentan tras timeout (8 s no se
 *   convierten en 17 s de esqueleto) y el esqueleto de seccion vence a
 *   los 15 s con error declarado y reintento, como el de ruta.
 *
 * Ejecucion: node --experimental-strip-types --test scripts/comunidad-skeleton-guard.test.ts
 */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const hub = readFileSync('app/(root)/comunidad/page.tsx', 'utf8');
const theses = readFileSync('components/research/CommunityTheses.tsx', 'utf8');
const thesesActions = readFileSync('lib/actions/community-theses.actions.ts', 'utf8');
const socialActions = readFileSync('lib/actions/thesis-social.actions.ts', 'utf8');
const researchTools = readFileSync('lib/actions/research-tools.actions.ts', 'utf8');

test('alertas se solapa con el hub, no va en serie antes', () => {
  const alertsStart = hub.indexOf('const alertsPromise = getUserAlertsResult();');
  const watchlist = hub.indexOf('const watchlist = await getWatchlistState();');
  const hubCall = hub.indexOf('const hub = await getCommunityHub(tickers);');
  const alertsAwait = hub.indexOf('const alerts = await alertsPromise;');
  assert.ok(alertsStart > -1 && watchlist > alertsStart);
  assert.ok(hubCall > watchlist && alertsAwait > hubCall);
  assert.doesNotMatch(hub, /await Promise\.all\(\[getWatchlistState\(\), getUserAlertsResult\(\)\]\)/);
});

test('foros de cartera progresivos, fuera de la carga bloqueante', () => {
  assert.match(hub, /async function QuietOwnedForums/);
  assert.match(hub, /<Suspense fallback=\{null\}>\s*<QuietOwnedForums tickers=\{tickers\} userId=\{userId\} \/>/);
  // La carga compartida del hub ya no espera a la cartera.
  const load = hub.slice(hub.indexOf('const loadCommunityHubData'), hub.indexOf('type Translator'));
  assert.doesNotMatch(load, /getPortfolioSummary/);
  assert.doesNotMatch(load, /ownedTickers/);
});

test('esqueleto de seccion con plazo y reintento', () => {
  assert.match(hub, /function SectionSkeleton\(\{ t, className/);
  assert.match(hub, /<TimedFallback/);
  assert.match(hub, /DEGRADED_TIMEOUT_SECONDS/);
  assert.equal(hub.match(/<Suspense fallback=\{<SectionSkeleton className="h-\d+" t=\{t\} \/>\}>/g)?.length, 3);
});

test('notificaciones de tesis no bloquean el feed', () => {
  assert.match(theses, /async function CommunityThesisNotifications/);
  assert.match(theses, /<Suspense fallback=\{null\}>\s*<CommunityThesisNotifications query=\{query\} \/>/);
  const feed = theses.slice(theses.indexOf('export async function CommunityTheses'));
  assert.doesNotMatch(feed, /getCommunityNotifications\(\)/);
});

test('lecturas de comunidad sin reintento tras timeout', () => {
  for (const source of [thesesActions, socialActions]) {
    assert.doesNotMatch(source, /timeoutMs: 8_000 \}\)/);
    assert.doesNotMatch(source, /timeoutMs: 8_000 \},/);
  }
  assert.match(thesesActions, /timeoutMs: 15_000, retryOnTimeout: false/);
  assert.match(
    researchTools,
    /'\/api\/knowledge\/community\/theses\?limit=50',\s*\{ fast: true, retryOnTimeout: false \}/,
  );
});
