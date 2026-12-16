/**
 * Guard validaciones y flujo natural de Comunidad (2026-12-15):
 * ticker inventado, tesis sin archivo, precio en formato español,
 * búsqueda ambigua y lista con «ZZZZNOPE» fallan con el motivo exacto
 * antes de subir/compartir, no con un genérico tras el viaje al motor.
 *
 * Ejecucion: node --experimental-strip-types --test scripts/comunidad-validaciones-guard.test.ts
 */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const source = (p: string) => readFileSync(p, 'utf8');

test('subir tesis valida archivo, título, ticker y precio antes del motor', () => {
  const actions = source('lib/actions/community-theses.actions.ts');
  assert.match(actions, /validateThesisFile\(file instanceof File \? file : null, undefined, locale\)/);
  assert.match(actions, /normalizeCommunityTicker/);
  assert.match(actions, /resolveVisibilityPrice\([\s\S]*?strictPrice: true/);
  // El cambio de visibilidad usa la misma validación (antes NaN).
  assert.equal(actions.match(/resolveVisibilityPrice\(/g)?.length, 2);
  const input = source('lib/research/community-thesis-input.ts');
  assert.match(input, /1\.000,50|miles/);
  // La copia vive en i18n (errors.thesisInput.tickerHint, es+en).
  assert.match(input, /errors\.thesisInput\.tickerHint/);
  const errorsEs = JSON.parse(readFileSync('lib/i18n/messages/es/errors.json', 'utf8'));
  assert.match(errorsEs.thesisInput.tickerHint, /no parece un símbolo bursátil/);
});

test('compartir lista enseña el motivo del motor y no duplica el aviso', () => {
  const actions = source('lib/actions/shared-lists.actions.ts');
  assert.match(actions, /backendMessageForRequest\(error\.message\)/);
  const panel = source('components/research/SharedListsPanel.tsx');
  assert.match(panel, /result\.message/);
  assert.equal(panel.match(/\{notice\}/g)?.length, 1, 'un solo aviso visible');
  assert.doesNotMatch(panel, /writeText\(link\)\.catch/);
  assert.match(panel, /copyFailed/);
});

test('backend: ZZZZNOPE no se guarda ni se comparte; ticker exacto primero', () => {
  const rules = source('data-engine/app/services/community_thesis_rules.py');
  assert.match(rules, /def validate_community_ticker/);
  const service = source('data-engine/app/services/community_thesis_service.py');
  assert.match(service, /validate_community_ticker\(/);
  assert.match(service, /exact_ticker/);
  assert.match(service, /Elige el archivo de tu tesis/);
  const lists = source('data-engine/app/services/shared_lists.py');
  assert.match(lists, /no parecen tickers/);
  assert.match(lists, /looks_like_ticker\(symbol\)/);
});

test('formulario móvil: archivo primero y resumen opcional al final', () => {
  const theses = source('components/research/CommunityTheses.tsx');
  const fileAt = theses.indexOf('communityTheses.fileLabel');
  const summaryAt = theses.indexOf('communityTheses.summaryLabel');
  const submitAt = theses.indexOf('communityTheses.upload', summaryAt);
  assert.ok(fileAt > -1 && fileAt < summaryAt && summaryAt < submitAt);
  assert.match(theses, /minLength=\{2\}/);
});
