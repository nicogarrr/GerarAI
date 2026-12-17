/**
 * Guard puerta pública de la comunidad (2026-12-16): fuera de sesión la
 * comunidad no existía — ni normas/moderación públicas, ni
 * descubrimiento — y «pública» en una tesis significa solo-miembros,
 * así que exponer tesis existentes en internet rompería el
 * consentimiento de sus autores.
 *
 * La página /comunidad-de-tesis es indexable y solo enseña conteos
 * agregados reales del motor (sin títulos, autores ni texto); si el
 * motor no responde, no hay cifras, nunca un cero inventado. El hub
 * /comunidad sigue tras sesión y bloqueado en robots.
 *
 * Ejecucion: node --experimental-strip-types --test scripts/comunidad-publica-guard.test.ts
 */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const source = (p: string) => readFileSync(p, 'utf8');

test('la puerta pública es indexable y el hub sigue privado', () => {
  const pages = source('lib/public/public-pages.ts');
  assert.match(pages, /\{ path: '\/comunidad-de-tesis', changeFrequency: 'weekly', priority: 0\.7 \}/);
  assert.match(pages, /ROBOTS_ALLOWED_PUBLIC_ROUTES = \[[\s\S]*?'\/comunidad-de-tesis',/);
  // El hub autenticado no se abre: sigue en la lista bloqueada.
  assert.match(pages, /ROBOTS_DISALLOWED_ROUTES = \[[\s\S]*?'\/comunidad',/);
  const gate = source('lib/auth/session-gate.ts');
  assert.match(gate, /'\/comunidad-de-tesis',/);
  const known = source('lib/routing/known-routes.ts');
  assert.match(known, /'\/comunidad-de-tesis',/);
});

test('conteos reales o nada: sin cifras inventadas ni contenido', () => {
  const page = source('app/(public)/comunidad-de-tesis/page.tsx');
  assert.match(page, /getCommunityPublicSummary/);
  assert.match(page, /data-testid="community-public-counts"/);
  assert.match(page, /data-testid="community-public-empty"/);
  // Sin resumen del motor no se pinta la sección de conteos.
  assert.match(page, /\{counts \? \(/);
  const summary = source('lib/public/community-summary.ts');
  assert.match(summary, /\/api\/community-theses\/public-summary/);
  assert.match(summary, /if \(!response\.ok\) return null;/);
  const service = source('data-engine/app/services/community_thesis_service.py');
  assert.match(service, /def public_summary\(db: Session\) -> dict\[str, int\]:/);
  // Solo lo visible para miembros: privadas y de pago no cuentan.
  assert.match(service, /public = CommunityThesisPublication\.visibility == "public"/);
  assert.match(service, /CommunityThesisComment\.status == "visible"/);
  assert.match(service, /CommunityProfile\.profile_public\.is_\(True\)/);
});

test('ruta pública con límite propio, antes del router privado', () => {
  const routes = source('data-engine/app/api/routes/community_theses.py');
  assert.match(routes, /@public_router\.get\("\/public-summary", response_model=CommunityPublicSummaryOut\)/);
  const main = source('data-engine/main.py');
  assert.match(main, /community_public_router/);
  assert.match(main, /enforce_public_community_rate_limit/);
  assert.ok(
    main.indexOf('community_public_router,') < main.indexOf('research_api_router,'),
    'el conteo público se monta antes que /{publication_id}',
  );
  const openapi = JSON.parse(source('data-engine/openapi.json'));
  assert.ok(openapi.paths['/api/community-theses/public-summary']?.get);
  assert.ok(openapi.components.schemas.CommunityPublicSummaryOut);
});

test('descubrimiento: nav pública, landing y normas del hub enlazan', () => {
  const layout = source('app/(public)/layout.tsx');
  assert.match(layout, /\{ href: publicNavHref\('\/comunidad-de-tesis', locale\), label: t\('landing\.nav\.community'\) \}/);
  const landing = source('components/landing/PublicLanding.tsx');
  assert.match(landing, /href: publicNavHref\('\/comunidad-de-tesis', locale\), cta: t\('landing\.whatsNew\.features\.community\.cta'\)/);
  assert.match(landing, /<LocaleBoundaryLink\b[^>]*\bhref=\{href\}[^>]*>\s*\{cta\}/);
  const hub = source('app/(root)/comunidad/page.tsx');
  assert.match(hub, /<Link\b[^>]*href="\/comunidad-de-tesis"[^>]*>\s*\{t\('research\.forum\.hubRulesPublicLink'\)\}\s*<\/Link>/);
});

test('copy es/en completa: normas, moderación, privacidad y pago sin cobro', () => {
  const es = JSON.parse(source('lib/i18n/messages/es/landing.json'));
  const en = JSON.parse(source('lib/i18n/messages/en/landing.json'));
  assert.deepEqual(
    Object.keys(es.communityPage).sort(),
    Object.keys(en.communityPage).sort(),
  );
  for (const key of Object.keys(es.communityPage)) {
    assert.equal(typeof es.communityPage[key], 'string', `es communityPage.${key}`);
    assert.ok(es.communityPage[key].length > 0, `es communityPage.${key} vacía`);
    assert.equal(typeof en.communityPage[key], 'string', `en communityPage.${key}`);
    assert.ok(en.communityPage[key].length > 0, `en communityPage.${key} vacía`);
  }
  assert.equal(typeof es.nav.community, 'string');
  assert.equal(typeof en.nav.community, 'string');
  assert.equal(typeof es.whatsNew.features.community.cta, 'string');
  assert.equal(typeof en.whatsNew.features.community.cta, 'string');
  // El pago preparado se dice sin cobrar en las dos lenguas.
  assert.match(es.communityPage.howPaidBody, /no se cobra/);
  assert.match(en.communityPage.howPaidBody, /nothing is charged/);
  const esResearch = JSON.parse(source('lib/i18n/messages/es/research.json'));
  const enResearch = JSON.parse(source('lib/i18n/messages/en/research.json'));
  assert.equal(typeof esResearch.forum.hubRulesPublicLink, 'string');
  assert.equal(typeof enResearch.forum.hubRulesPublicLink, 'string');
});
