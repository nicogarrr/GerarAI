/**
 * Guard comunidad viva sin fingir (2026-12-15): la comunidad vacía se
 * llena con contenido real y primer paso accionable, nunca con actividad
 * sembrada ni publicaciones en nombre de nadie.
 *
 * - Foro sin comentarios: plantillas que rellenan TU borrador editable
 *   (solo con el borrador vacío; nada se publica solo).
 * - Feed de tesis: autor enlaza a su perfil (seguirle), ticker a su foro
 *   (debatir) y «Comentar» visible sin abrir primero la lectura completa.
 * - Tesis vacías y comunidad tranquila: siguiente acción concreta; la
 *   lectura real (cartas, conceptos, inversores) va una sola vez, en el
 *   índice del hub, no repetida en la sección tranquila.
 *
 * Ejecucion: node --experimental-strip-types --test scripts/comunidad-viva-guard.test.ts
 */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const source = (p: string) => readFileSync(p, 'utf8');

test('foro vacio ofrece plantillas que rellenan el borrador sin publicar', () => {
  const forum = source('components/research/CompanyForum.tsx');
  assert.match(forum, /data-testid="forum-debate-starters"/);
  assert.match(forum, /!parent && !draft\.trim\(\)/);
  assert.match(forum, /setDraft\(t\(template, \{ ticker \}\)\)/);
  for (const key of ['starterThesis', 'starterRisk', 'starterValuation']) {
    assert.match(forum, new RegExp(`research\\.forum\\.${key}`));
  }
});

test('feed de tesis: seguir al autor, debatir el ticker y comentar desde la lista', () => {
  const theses = source('components/research/CommunityTheses.tsx');
  assert.match(theses, /investorProfileHref\(thesis\.author\)/);
  assert.match(theses, /\/research\/\$\{encodeURIComponent\(thesis\.ticker\)\}\/foro/);
  assert.match(theses, /data-testid="community-thesis-comment-link"/);
  assert.match(theses, /#community-thesis-comments-\$\{thesis\.id\}/);
  assert.match(theses, /id=\{`community-thesis-comments-\$\{thesis\.id\}`\}/);
});

test('vacios accionables: subir/buscar tesis y lectura real en comunidad tranquila', () => {
  const theses = source('components/research/CommunityTheses.tsx');
  assert.match(theses, /data-testid="community-theses-empty"/);
  // Rediseño Comunidad vacía (#9869): el vacío es una línea de estado y
  // el alta plegada va JUSTO ENCIMA (sin enlace-ancla ni botones que
  // repetían ambas acciones); el pin exige esa proximidad.
  assert.match(theses, /id="community-theses-upload"/);
  assert.ok(
    theses.indexOf('community-theses-upload-details') > -1
      && theses.indexOf('community-theses-upload-details') < theses.indexOf('community-theses-empty'),
    'el alta plegada precede al estado vacío',
  );
  const hub = source('app/(root)/comunidad/page.tsx');
  // Cartas/Aprender/Inversores ya van en el acordeón del lateral:
  // los chips de lectura de la sección tranquila duplicaban esa
  // navegación en la comunidad vacía.
  assert.doesNotMatch(hub, /HubChildren/); // sin subnav duplicada del lateral
  assert.doesNotMatch(hub, /community-quiet-reading/);
  assert.doesNotMatch(hub, /hubQuietReading/);
});

test('copy nueva en es y en con los mismos placeholders', () => {
  const es = JSON.parse(source('lib/i18n/messages/es/research.json'));
  const en = JSON.parse(source('lib/i18n/messages/en/research.json'));
  for (const key of [
    'starterTitle', 'starterThesisLabel', 'starterThesis', 'starterRiskLabel',
    'starterRisk', 'starterValuationLabel', 'starterValuation',
  ]) {
    assert.equal(typeof es.forum[key], 'string', `es forum.${key}`);
    assert.equal(typeof en.forum[key], 'string', `en forum.${key}`);
  }
  for (const key of ['debateTicker', 'viewAuthorProfile']) {
    assert.equal(typeof es.communityTheses[key], 'string', `es communityTheses.${key}`);
    assert.equal(typeof en.communityTheses[key], 'string', `en communityTheses.${key}`);
  }
  // Tras #9869 el vacío es una línea que manda al alta de encima.
  assert.equal(typeof es.communityTheses.empty, 'string', 'es communityTheses.empty');
  assert.equal(typeof en.communityTheses.empty, 'string', 'en communityTheses.empty');
  // Los chips de lectura y el hint de la seccion tranquila se quitaron
  // de la UI (navegacion duplicada / instruccion repetida): su copy no
  // debe volver al diccionario como huerfana (check:i18n la caza).
  for (const key of [
    'hubQuietHint', 'hubQuietReadingTitle', 'hubQuietReadingLetters',
    'hubQuietReadingConcepts', 'hubQuietReadingInvestors',
  ]) {
    assert.equal(es.forum[key], undefined, `es forum.${key} huerfana`);
    assert.equal(en.forum[key], undefined, `en forum.${key} huerfana`);
  }
  assert.match(es.forum.starterThesis, /\{ticker\}/);
  assert.match(en.forum.starterThesis, /\{ticker\}/);
  assert.match(es.communityTheses.empty, /Sube la primera/);
  assert.match(en.communityTheses.empty, /Upload the first one/);
});
