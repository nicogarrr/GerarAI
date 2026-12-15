/**
 * Guard comunidad viva sin fingir (2026-12-15): la comunidad vacía se
 * llena con contenido real y primer paso accionable, nunca con actividad
 * sembrada ni publicaciones en nombre de nadie.
 *
 * - Foro sin comentarios: plantillas que rellenan TU borrador editable
 *   (solo con el borrador vacío; nada se publica solo).
 * - Feed de tesis: autor enlaza a su perfil (seguirle), ticker a su foro
 *   (debatir) y «Comentar» visible sin abrir primero la lectura completa.
 * - Tesis vacías y comunidad tranquila: siguiente acción concreta y
 *   lectura real ya existente (cartas, conceptos, inversores referentes).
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
  assert.match(theses, /href="#community-theses-upload"/);
  assert.match(theses, /id="community-theses-upload"/);
  const hub = source('app/(root)/comunidad/page.tsx');
  assert.match(hub, /data-testid="community-quiet-reading"/);
  for (const href of ['/inversores/cartas', '/inversores/aprender', '/inversores']) {
    assert.match(hub, new RegExp(`'${href}'`));
  }
});

test('copy nueva en es y en con los mismos placeholders', () => {
  const es = JSON.parse(source('lib/i18n/messages/es/research.json'));
  const en = JSON.parse(source('lib/i18n/messages/en/research.json'));
  for (const key of [
    'starterTitle', 'starterThesisLabel', 'starterThesis', 'starterRiskLabel',
    'starterRisk', 'starterValuationLabel', 'starterValuation',
    'hubQuietReadingTitle', 'hubQuietReadingLetters',
    'hubQuietReadingConcepts', 'hubQuietReadingInvestors',
  ]) {
    assert.equal(typeof es.forum[key], 'string', `es forum.${key}`);
    assert.equal(typeof en.forum[key], 'string', `en forum.${key}`);
  }
  for (const key of ['emptyHint', 'emptyFindCompany', 'debateTicker', 'viewAuthorProfile']) {
    assert.equal(typeof es.communityTheses[key], 'string', `es communityTheses.${key}`);
    assert.equal(typeof en.communityTheses[key], 'string', `en communityTheses.${key}`);
  }
  assert.match(es.forum.starterThesis, /\{ticker\}/);
  assert.match(en.forum.starterThesis, /\{ticker\}/);
  assert.match(es.communityTheses.emptyHint, /nace privada/);
  assert.match(en.communityTheses.emptyHint, /starts private/);
});
