/**
 * Guard seed demo de Comunidad: el contenido sembrado y el de pruebas
 * E2E no se enseña a una persona real sin opt-in expreso
 * (COMMUNITY_DEMO_VISIBLE=1, donde va etiquetado demo_* / [DEMO] con
 * aviso e insignia Demo) y nunca cuenta en los conteos. Con cero
 * usuarios, la beta se presenta vacía y honesta, no como demo.
 *
 * Ejecucion: node --experimental-strip-types --test scripts/comunidad-demo-guard.test.ts
 */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const source = (p: string) => readFileSync(p, 'utf8');

test('feed, comentarios, descubrir y perfil marcan el contenido demo', () => {
  // Un solo predicado demo/E2E en el frontend, espejo del motor: el
  // contenido E2E visible (modo demo o lo propio) también va etiquetado.
  const demo = source('lib/research/community-demo.ts');
  assert.match(demo, /isCommunityDemoAuthor/);
  assert.match(demo, /isCommunityDemoTitle/);
  assert.match(demo, /isCommunityDemoBody/);
  assert.match(demo, /e2e_/);

  const theses = source('components/research/CommunityTheses.tsx');
  assert.match(theses, /isCommunityDemoAuthor\(thesis\.author\)/);
  assert.match(theses, /isCommunityDemoTitle\(thesis\.title\)/);
  assert.match(theses, /data-testid="community-demo-notice"/);
  assert.match(theses, /data-testid="community-demo-badge"/);
  assert.match(theses, /research\.communityTheses\.demoNotice/);
  assert.match(theses, /research\.communityTheses\.demoBadge/);

  const panel = source('components/research/InvestorProfilePanel.tsx');
  assert.match(panel, /isCommunityDemoAuthor\(profile\.username\)/);
  assert.match(panel, /data-testid="community-demo-badge"/);

  const profile = source('app/(root)/comunidad/inversor/[username]/page.tsx');
  assert.match(profile, /isCommunityDemoAuthor\(profile\.username\)/);
  assert.match(profile, /data-testid="community-demo-notice"/);
});

test('el seed es idempotente, limpiable y no cuenta en público', () => {
  const seed = source('data-engine/app/services/community_demo_seed.py');
  assert.match(seed, /DEMO_USERNAME_PREFIX = "demo_"/);
  assert.match(seed, /\[DEMO\]/);
  assert.match(seed, /def seed_community_demo/);
  assert.match(seed, /def cleanup_community_demo/);
  assert.match(seed, /portfolio_public=False/);

  const service = source('data-engine/app/services/community_thesis_service.py');
  assert.match(service, /def _not_demo\(column\)/);
  assert.match(service, /_not_demo\(CommunityThesisPublication\.author_username\)/);
  assert.match(service, /_not_demo\(CommunityThesisComment\.author_username\)/);
  assert.match(service, /not_demo\(CommunityProfile\.username\)/);
  // Ni dentro: me gusta/comentarios/forks sembrados no suman contadores.
  assert.match(service, /_not_demo\(CommunityThesisLike\.author_username\)/);
  assert.match(service, /demo_last/);
  // Sin opt-in, el feed (y su total) excluye demo/E2E salvo lo propio.
  assert.match(service, /if not demo_visible\(\):/);
  assert.match(service, /not_demo_title\(CommunityThesisPublication\.title\)/);

  // Un solo predicado demo/E2E para todas las superficies.
  const visibility = source('data-engine/app/services/community_demo_visibility.py');
  assert.match(visibility, /COMMUNITY_DEMO_VISIBLE/);
  assert.match(visibility, /def not_demo_author/);
  assert.match(visibility, /e2e/);

  const profiles = source('data-engine/app/services/community_profiles.py');
  assert.match(profiles, /_not_demo_follower/);
  assert.match(profiles, /demo-user-/);

  // Los prefijos demo_* y e2e_* no se pueden reclamar como nombre real:
  // su contenido se oculta de Comunidad.
  const policy = source('lib/auth/username-policy.ts');
  assert.match(policy, /validateUsernameForClaim/);
  assert.match(policy, /DEMO_USERNAME_PREFIX = 'demo_'/);
  assert.match(policy, /E2E_USERNAME_PREFIX = 'e2e_'/);
  for (const claim of [
    'lib/actions/username.actions.ts',
    'lib/actions/auth.actions.ts',
    'lib/better-auth/auth.ts',
  ]) {
    assert.match(source(claim), /validateUsernameForClaim/, claim);
  }

  const cli = source('data-engine/scripts/seed_community_demo.py');
  assert.match(cli, /--cleanup/);
  assert.match(cli, /--apply/);
});

test('el perfil enlaza las tesis subidas del autor, nunca las privadas', () => {
  // Autor → perfil → tesis: sin las publicaciones de comunidad, un
  // perfil demo (solo tesis subidas) se veía «sin tesis publicadas».
  const service = source('data-engine/app/services/community_profiles.py');
  assert.match(service, /CommunityThesisPublication\.visibility\.in_\(\("public", "paid"\)\)/);
  assert.match(service, /"publication_id": pub\.id/);

  const profile = source('app/(root)/comunidad/inversor/[username]/page.tsx');
  assert.match(profile, /\/comunidad\?leer=\$\{thesis\.publication_id\}/);
});

test('el debate demo se ve etiquetado y no cuenta como actividad', () => {
  const seed = source('data-engine/app/services/community_demo_seed.py');
  assert.match(seed, /_FORUM_POSTS/);
  assert.match(seed, /"\[DEMO\] /);
  assert.match(seed, /forum_posts_skipped/);
  assert.match(seed, /delete\(CompanyPost\)/);

  // Hub: sin opt-in, recientes es solo debate real (si no hay, vacío
  // honesto y no la sección de 50 foros sin debate); activos, seguidas
  // y referentes excluyen demo/E2E de los conteos siempre.
  const forum = source('data-engine/app/services/company_forum.py');
  assert.match(forum, /def _not_demo\(column\)/);
  assert.match(forum, /listed = visible if demo_visible\(\) else and_\(visible, _real_post\(\)\)/);
  assert.match(forum, /not_demo_body\(CompanyPost\.body\)/);

  // Descubrir perfiles y biblioteca de listas: mismo filtro, lo
  // propio siempre visible para poder revocarlo.
  const profiles = source('data-engine/app/services/community_profiles.py');
  assert.match(profiles, /not_demo_author\(CommunityProfile\.username\)/);
  const lists = source('data-engine/app/services/shared_lists.py');
  assert.match(lists, /_library_visible\(tenant_id, user_id\)/);
  assert.match(lists, /not_demo_title\(SharedList\.title\)/);

  const page = source('app/(root)/comunidad/page.tsx');
  assert.match(page, /isCommunityDemoAuthor\(post\.author\)/);
  assert.match(page, /isCommunityDemoBody\(post\.body\)/);
  assert.match(page, /data-testid="community-forum-demo-badge"/);
  assert.match(page, /data-testid="community-forum-demo-notice"/);
  assert.match(page, /research\.forum\.hubQuietDemoNote/);

  const companyForum = source('components/research/CompanyForum.tsx');
  assert.match(companyForum, /isCommunityDemoAuthor\(post\.author\)/);
  assert.match(companyForum, /isCommunityDemoBody\(post\.body\)/);
  assert.match(companyForum, /data-testid="community-forum-demo-badge"/);
});

test('copy beta vacía honesta y demo en es y en', () => {
  const es = JSON.parse(source('lib/i18n/messages/es/research.json'));
  const en = JSON.parse(source('lib/i18n/messages/en/research.json'));
  for (const dict of [es, en]) {
    assert.equal(typeof dict.communityTheses.demoBadge, 'string');
    assert.equal(typeof dict.communityTheses.demoNotice, 'string');
    assert.ok(dict.communityTheses.demoNotice.length > 20);
    assert.equal(typeof dict.forum.hubQuietDemoNote, 'string');
    assert.ok(dict.forum.hubQuietDemoNote.length > 20);
    // El vacío dice beta y que la demo está oculta, no «si ves demo».
    assert.match(dict.forum.hubQuietTitle, /beta/i);
  }
});

test('sin opt-in tampoco hay enlace directo ni comentarios demo/E2E', () => {
  // El feed ocultaba la demo pero ?leer=<id>, el perfil directo, los
  // comentarios de tesis/empresa y la bandeja la seguían enseñando.
  const visibility = source('data-engine/app/services/community_demo_visibility.py');
  assert.match(visibility, /def is_demo_author/);
  assert.match(visibility, /def is_demo_title/);
  assert.match(visibility, /def is_demo_body/);
  const service = source('data-engine/app/services/community_thesis_service.py');
  assert.match(service, /def _demo_hidden/);
  assert.match(service, /not_demo_body\(CommunityThesisComment\.body\)/);
  assert.match(service, /not_demo_title\(CommunityThesisPublication\.title\)/);
  const profiles = source('data-engine/app/services/community_profiles.py');
  assert.match(profiles, /is_demo_author\(row\.username\)/);
  const comments = source('data-engine/app/services/thesis_comments.py');
  assert.match(comments, /is_demo_author\(row\.author_username\)/);
  const forum = source('data-engine/app/services/company_forum.py');
  // El hilo directo usa _demo_post (autor/cuerpo/tenant), no solo cuerpo.
  assert.match(forum, /_demo_post\(db, parent\)/);
  assert.match(forum, /is_demo_body\(row\.body\)/);
  const social = source('data-engine/app/services/thesis_social.py');
  assert.match(social, /not_demo_body\(CompanyPost\.body\)/);
  // Username único: sin alias de foro aparte y demo/e2e no reclamables.
  const policy = source('lib/auth/username-policy.ts');
  assert.match(policy, /segments\.some\(\(seg\) => seg === 'demo' \|\| seg === 'e2e'\)/);
  assert.match(policy, /segments\[0\] === 'prueba'/);
});

test('identidad prueba_e2e y seguidos tampoco salen sin opt-in', () => {
  // «prueba_e2e_gerarai» no empieza por e2e_: el predicado es por
  // segmentos en motor, frontend y reserva de nombre, y la lista de
  // seguidos (perfil y alias) aplica el mismo filtro.
  const visibility = source('data-engine/app/services/community_demo_visibility.py');
  assert.match(visibility, /_TEST_FIRST_SEGMENTS = \("prueba", "test", "testing"\)/);
  assert.match(visibility, /prueba_e2e_gerarai/);
  const demo = source('lib/research/community-demo.ts');
  assert.match(demo, /segments\[0\] === 'prueba'/);
  const policy = source('lib/auth/username-policy.ts');
  assert.match(policy, /segments\.some\(\(seg\) => seg === 'demo' \|\| seg === 'e2e'\)/);
  const profiles = source('data-engine/app/services/community_profiles.py');
  assert.match(profiles, /if not is_demo_author\(row\.username\)/);
  assert.match(profiles, /if not is_demo_author\(alias\)/);
  assert.match(profiles, /if is_demo_author\(username\):/);
  const unit = source('data-engine/tests/test_community_demo_visibility.py');
  assert.match(unit, /prueba_e2e_gerarai/);
  assert.match(unit, /democracia/);
});

test('colecciones y listas demo no salen como actividad real y la visibilidad se lee', () => {
  // Colecciones públicas: era la única lista sin filtro demo/E2E.
  const social = source('data-engine/app/services/thesis_social.py');
  assert.match(social, /def _collection_real\(\)/);
  assert.match(social, /not_demo_author\(ThesisCollection\.author_username\)/);
  assert.match(social, /not_demo_title\(ThesisCollection\.name\)/);
  assert.match(social, /not_demo_title\(ThesisCollection\.description\)/);
  assert.match(social, /not_demo_tenant\(ThesisCollection\.tenant_id\)/);
  assert.match(social, /visible_only=True/);

  // En modo demo, listas y colecciones van con insignia y aviso, como
  // tesis/perfiles/foro; y tus listas/colecciones dicen quién las ve.
  for (const file of [
    'components/research/SharedListsPanel.tsx',
    'components/research/ThesisSocialInbox.tsx',
  ]) {
    const panel = source(file);
    assert.match(panel, /isCommunityDemoAuthor/, file);
    assert.match(panel, /isCommunityDemoTitle/, file);
    assert.match(panel, /data-testid="community-demo-badge"/, file);
    assert.match(panel, /data-testid="community-demo-notice"/, file);
  }
  const lists = source('components/research/SharedListsPanel.tsx');
  assert.match(lists, /list\.visibility === 'community'/);
  const inbox = source('components/research/ThesisSocialInbox.tsx');
  assert.match(inbox, /collection\.visibility === 'public'/);

  // Tesis de biblioteca en el hub y tesis/listas del perfil: insignia
  // demo también ahí, no solo en el feed.
  const hub = source('app/(root)/comunidad/page.tsx');
  assert.match(hub, /isCommunityDemoTitle\(thesis\.title\)/);
  const profile = source('app/(root)/comunidad/inversor/[username]/page.tsx');
  assert.match(profile, /isCommunityDemoTitle\(thesis\.title\)/);
  assert.match(profile, /isCommunityDemoTitle\(list\.title\)/);

  // «Pública» a secas se leía como internet: las etiquetas dicen
  // miembros, y la lista solo-enlace dice que no pide cuenta.
  const es = JSON.parse(source('lib/i18n/messages/es/research.json'));
  const en = JSON.parse(source('lib/i18n/messages/en/research.json'));
  const esUi = JSON.parse(source('lib/i18n/messages/es/ui.json'));
  const enUi = JSON.parse(source('lib/i18n/messages/en/ui.json'));
  assert.match(es.communityTheses.public, /miembros/);
  assert.match(es.communityTheses.private, /solo tú/);
  assert.match(es.sharedLists.visibilityLink, /sin cuenta/);
  assert.match(es.sharedLists.visibilityCommunity, /miembros/);
  assert.match(esUi.thesisSocial.publicCollections, /miembros/);
  assert.match(en.communityTheses.public, /members/);
  assert.match(en.communityTheses.private, /only you/);
  assert.match(en.sharedLists.visibilityLink, /no account/);
  assert.match(enUi.thesisSocial.publicCollections, /members/);
});
