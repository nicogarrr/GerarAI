/**
 * Guard fluidez social (2026-12-16): seguir a un autor se hace en un
 * toque desde su tarjeta o su comentario, sin pasar por su perfil; el
 * @autor solo enlaza si abrió perfil (sin perfil era un 404), y el feed
 * pone primero a quien ya sigues. Sin actividad inventada: el estado
 * viene del backend en lote (author_following/author_profile_public).
 *
 * Ejecucion: node --experimental-strip-types --test scripts/comunidad-seguir-autor-guard.test.ts
 */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const source = (p: string) => readFileSync(p, 'utf8');

test('la tarjeta y el comentario ofrecen seguir en un toque', () => {
  const panel = source('components/research/CommunityTheses.tsx');
  assert.match(panel, /data-testid="community-author-follow"/);
  assert.match(panel, /data-testid="community-comment-author-follow"/);
  assert.match(panel, /toggleCommunityAuthorFollow\.bind\(/);
  // Solo si el perfil está abierto o ya le sigues (dejar de seguir
  // funciona aunque lo haya cerrado): nunca un botón que nace en 404.
  assert.match(panel, /thesis\.author_profile_public \|\| thesis\.author_following/);
  assert.match(panel, /comment\.author_profile_public \|\| comment\.author_following/);
  const actions = source('lib/actions/community-theses.actions.ts');
  assert.match(actions, /export async function toggleCommunityAuthorFollow/);
  assert.match(actions, /\/api\/community\/profiles\/\$\{encodeURIComponent\(name\)\}\/follow/);
  assert.match(actions, /method: following \? 'DELETE' : 'POST'/);
});

test('el @autor sin perfil público no enlaza a un 404', () => {
  const panel = source('components/research/CommunityTheses.tsx');
  assert.match(panel, /thesis\.author_profile_public\s*\n?\s*\? \(/);
  assert.match(panel, /comment\.author_profile_public \? \(/);
});

test('el backend marca autor en lote y ordena seguidos primero', () => {
  const service = source('data-engine/app/services/community_thesis_service.py');
  assert.match(service, /def _author_social\(/);
  assert.match(service, /"author_following": not owner and author_pair in followed_authors/);
  assert.match(service, /"author_profile_public": not owner and author_pair in public_authors/);
  assert.match(service, /followed_first = case\(\(followed_join\.id\.is_not\(None\), 0\), else_=1\)/);
  const route = source('data-engine/app/api/routes/community_theses.py');
  assert.match(route, /author_following: bool = False/);
  assert.match(route, /author_profile_public: bool = False/);
});

test('las claves de seguir autor existen en es y en', () => {
  const es = JSON.parse(source('lib/i18n/messages/es/research.json'));
  const en = JSON.parse(source('lib/i18n/messages/en/research.json'));
  assert.match(es.communityTheses.followAuthor, /Seguir a @\{author\}/);
  assert.match(es.communityTheses.unfollowAuthor, /Dejar de seguir a @\{author\}/);
  assert.match(en.communityTheses.followAuthor, /Follow @\{author\}/);
  assert.match(en.communityTheses.unfollowAuthor, /Unfollow @\{author\}/);
});
