/**
 * Guard orden del hub de Comunidad (2026-12-16): lo accionable primero,
 * lo plegado al final, y una sola zona de tesis.
 *
 * - Las tesis compartidas desde Biblioteca van justo tras el feed de
 *   tesis de la comunidad, no tras alertas y reputación, donde parecían
 *   una segunda lista duplicada al final de la página. Su explicación
 *   va en la (i) del título, no en un párrafo bajo él.
 * - Descubrir/seguir inversores va tras la bandeja, no a ocho secciones
 *   de distancia; las listas compartidas van antes de los <details> de
 *   reputación y normas.
 * - La tarjeta de comentario del hub se define una vez y la usan
 *   Descubrir y tus seguidas (eran dos copias idénticas del mismo JSX).
 *
 * Ejecucion: node --experimental-strip-types --test scripts/comunidad-orden-hub-guard.test.ts
 */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const hub = readFileSync('app/(root)/comunidad/page.tsx', 'utf8');
const at = (needle: string) => {
  const index = hub.indexOf(needle);
  assert.ok(index > -1, `falta ${needle}`);
  return index;
};

test('una sola zona de tesis: Biblioteca justo tras el feed', () => {
  assert.ok(at('<CommunityTheses') < at('library-community-theses-title'));
  assert.ok(at('library-community-theses-title') < at('community-jump-title'));
  // Explicación en la (i), no en párrafo bajo el título.
  assert.match(
    hub,
    /<InfoTip label=\{t\('knowledge\.communityTheses'\)\}><p>\{t\('knowledge\.communityThesesHint'\)\}<\/p><\/InfoTip>/,
  );
  assert.doesNotMatch(hub, /className="mt-1 text-sm text-gray-400">\{t\('knowledge\.communityThesesHint'\)\}/);
});

test('seguir inversores y listas antes que lo plegado', () => {
  assert.ok(at('<ThesisSocialInbox') < at('<InvestorDiscoverPanel />'));
  assert.ok(at('<InvestorDiscoverPanel />') < at('community-discover-title'));
  assert.ok(at('<SharedListsPanel') < at('community-reputation-title'));
  assert.ok(at('community-reputation-title') < at('community-rules-title'));
});

test('tarjeta de comentario definida una vez', () => {
  assert.equal(hub.match(/const postCard = /g)?.length, 1);
  assert.match(hub, /\{discoverRecent\.map\(postCard\)\}/);
  assert.match(hub, /\{followedRecent\.map\(postCard\)\}/);
  assert.doesNotMatch(hub, /\{(?:discoverRecent|followedRecent)\.map\(\(post\) => \(/);
});
