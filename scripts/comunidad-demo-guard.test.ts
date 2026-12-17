/**
 * Guard seed demo de Comunidad: el contenido sembrado para probar el
 * feed va siempre etiquetado (demo_* / [DEMO], aviso e insignia Demo)
 * y fuera de los conteos públicos. Nunca actividad real fingida.
 *
 * Ejecucion: node --experimental-strip-types --test scripts/comunidad-demo-guard.test.ts
 */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const source = (p: string) => readFileSync(p, 'utf8');

test('feed, comentarios, descubrir y perfil marcan el contenido demo', () => {
  const theses = source('components/research/CommunityTheses.tsx');
  assert.match(theses, /author\?\.startsWith\('demo_'\)/);
  assert.match(theses, /thesis\.title\.startsWith\('\[DEMO\]'\)/);
  assert.match(theses, /data-testid="community-demo-notice"/);
  assert.match(theses, /data-testid="community-demo-badge"/);
  assert.match(theses, /research\.communityTheses\.demoNotice/);
  assert.match(theses, /research\.communityTheses\.demoBadge/);

  const panel = source('components/research/InvestorProfilePanel.tsx');
  assert.match(panel, /profile\.username\.startsWith\('demo_'\)/);
  assert.match(panel, /data-testid="community-demo-badge"/);

  const profile = source('app/(root)/comunidad/inversor/[username]/page.tsx');
  assert.match(profile, /profile\.username\.startsWith\('demo_'\)/);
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

  const profiles = source('data-engine/app/services/community_profiles.py');
  assert.match(profiles, /_not_demo_follower/);
  assert.match(profiles, /demo-user-/);

  // El prefijo demo_* no se puede reclamar como nombre real.
  const policy = source('lib/auth/username-policy.ts');
  assert.match(policy, /validateUsernameForClaim/);
  assert.match(policy, /DEMO_USERNAME_PREFIX = 'demo_'/);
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

  // Hub: recientes enseñan la demo etiquetada; activos, seguidas y
  // referentes la excluyen (nunca debate real en los conteos).
  const forum = source('data-engine/app/services/company_forum.py');
  assert.match(forum, /def _not_demo\(column\)/);
  assert.equal((forum.match(/_not_demo\(CompanyPost\.author_username\)/g) ?? []).length, 4);

  const page = source('app/(root)/comunidad/page.tsx');
  assert.match(page, /post\.author\.startsWith\('demo_'\)/);
  assert.match(page, /data-testid="community-forum-demo-badge"/);
  assert.match(page, /data-testid="community-forum-demo-notice"/);
  assert.match(page, /research\.forum\.hubQuietDemoNote/);

  const companyForum = source('components/research/CompanyForum.tsx');
  assert.match(companyForum, /post\.author\?\.startsWith\('demo_'\)/);
  assert.match(companyForum, /data-testid="community-forum-demo-badge"/);
});

test('copy demo en es y en', () => {
  const es = JSON.parse(source('lib/i18n/messages/es/research.json'));
  const en = JSON.parse(source('lib/i18n/messages/en/research.json'));
  for (const dict of [es, en]) {
    assert.equal(typeof dict.communityTheses.demoBadge, 'string');
    assert.equal(typeof dict.communityTheses.demoNotice, 'string');
    assert.ok(dict.communityTheses.demoNotice.length > 20);
    assert.equal(typeof dict.forum.hubQuietDemoNote, 'string');
    assert.ok(dict.forum.hubQuietDemoNote.length > 20);
  }
});
