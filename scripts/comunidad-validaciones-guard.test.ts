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

function assertBackendContract(rules: string, service: string, lists: string): void {
  assert.match(rules, /def validate_community_ticker/);
  const upload = service.match(/^def publish_upload\([\s\S]*?(?=^def )/m)?.[0] ?? '';
  assert.match(upload, /validate_community_ticker\([\s\S]*?KnowledgeLibraryService\(\)\.ingest_bytes/, 'upload validates the symbol before ingestion');
  assert.match(upload, /Elige el archivo de tu tesis/);
  const create = lists.match(/^def create\([\s\S]*?(?=^def )/m)?.[0] ?? '';
  assert.match(create, /if not looks_like_ticker\(item\["symbol"\]\)[\s\S]*?raise CommentError\([\s\S]*?no parecen tickers[\s\S]*?db\.add\(row\)/, 'watchlist sharing checks the symbol before persisting');
  assert.match(lists, /looks_like_ticker\(symbol\)/); // Al copiar también se filtra la forma.
  const feed = service.match(/^def feed\([\s\S]*?(?=^def )/m)?.[0] ?? '';
  assert.match(feed, /order\s*=\s*\(\s*\(case\(\(func\.upper\(CommunityThesisPublication\.ticker\)\s*== needle\.upper\(\), 0\), else_=1\), followed_first/, 'exact symbol ranks before followed authors');
  assert.match(feed, /\.order_by\(\*order,/);
}

test('backend: ZZZZNOPE no se guarda ni se comparte; ticker exacto primero', () => {
  const rules = source('data-engine/app/services/community_thesis_rules.py');
  const service = source('data-engine/app/services/community_thesis_service.py');
  const lists = source('data-engine/app/services/shared_lists.py');
  assertBackendContract(rules, service, lists);
  for (const [before, after, failure] of [
    ['== needle.upper(), 0), else_=1), followed_first', '== needle.upper(), 1), else_=0), followed_first', /exact symbol ranks/],
    ['normalized_ticker = validate_community_ticker(', 'normalized_ticker = (', /before ingestion/],
  ] as const) {
    const mutant = service.replace(before, after);
    assert.notEqual(mutant, service, 'negative control must change the community service');
    assert.throws(() => assertBackendContract(rules, mutant, lists), failure);
  }
  const noShareValidation = lists.replace('if not looks_like_ticker(item["symbol"])]', 'if False]');
  assert.notEqual(noShareValidation, lists);
  assert.throws(() => assertBackendContract(rules, service, noShareValidation), /before persisting/);
});

test('formulario móvil: archivo primero y resumen opcional al final', () => {
  const theses = source('components/research/CommunityTheses.tsx');
  const fileAt = theses.indexOf('communityTheses.fileLabel');
  const summaryAt = theses.indexOf('communityTheses.summaryLabel');
  const submitAt = theses.indexOf('communityTheses.upload', summaryAt);
  assert.ok(fileAt > -1 && fileAt < summaryAt && summaryAt < submitAt);
  assert.match(theses, /minLength=\{2\}/);
});
