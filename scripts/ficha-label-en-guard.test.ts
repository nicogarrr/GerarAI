import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
// @ts-expect-error TS5097: node --experimental-strip-types necesita la extensión.
import { FICHA_STATUS_KEYS } from '../lib/research/ficha-enum-keys.ts';
// @ts-expect-error TS5097: node --experimental-strip-types necesita la extensión.
import { RATING_KEYS } from '../lib/research/rating-keys.ts';

const page = readFileSync('app/(root)/research/[ticker]/page.tsx', 'utf8');
const es = JSON.parse(readFileSync('lib/i18n/messages/es/research.json', 'utf8'));
const en = JSON.parse(readFileSync('lib/i18n/messages/en/research.json', 'utf8'));

test('los enums de estado de la ficha resuelven a research.labels.* con ES y EN presentes', () => {
  const keys = Object.keys(FICHA_STATUS_KEYS);
  assert.ok(keys.length > 35, `catálogo sospechosamente pequeño: ${keys.length}`);
  for (const [enumValue, key] of Object.entries(FICHA_STATUS_KEYS)) {
    const leaf = key.replace(/^research\.labels\./, '');
    assert.ok(key.startsWith('research.labels.'), `${enumValue} apunta fuera de research.labels: ${key}`);
    assert.equal(typeof es.labels[leaf], 'string', `falta es ${key}`);
    assert.equal(typeof en.labels[leaf], 'string', `falta en ${key}`);
    assert.ok(es.labels[leaf].trim().length > 0 && en.labels[leaf].trim().length > 0, `${key} vacío`);
  }
  // Sin claves muertas: research.labels no tiene entradas que ningún enum use.
  const used = new Set(Object.values(FICHA_STATUS_KEYS).map((k) => k.replace('research.labels.', '')));
  assert.deepEqual(Object.keys(es.labels).sort(), [...used].sort());
  assert.deepEqual(Object.keys(en.labels), Object.keys(es.labels));
});

test('los ratings y estados compartidos reutilizan RATING_KEYS del memo (misma fuente)', () => {
  for (const v of ['buy', 'sell', 'hold', 'attractive', 'incomplete_price', 'blocked', 'insufficient_data', 'quema_de_caja']) {
    assert.ok(RATING_KEYS[v], `falta ${v} en RATING_KEYS`);
  }
});

test('label() de la ficha traduce por i18n y cae a etiquetaValor para enums desconocidos', () => {
  assert.match(page, /Object\.hasOwn\(FICHA_STATUS_KEYS, value\) \? FICHA_STATUS_KEYS\[value\]/);
  assert.match(page, /Object\.hasOwn\(RATING_KEYS, value\) \? RATING_KEYS\[value\] : undefined;/);
  // Object.hasOwn: un valor 'constructor' no puede resolver a una clave del
  // prototipo (caería a etiquetaValor, nunca a t()).
  assert.equal(Object.hasOwn(FICHA_STATUS_KEYS, 'constructor'), false);
  assert.match(page, /return key \? t\(key\) : etiquetaValor\(value, locale\);/);
  assert.doesNotMatch(page, /STATUS_LABELS_EN|RATING_LABELS_EN|status-labels-en/);
  // Sin catálogos ES hardcodeados: el techo de texto a mano de la ficha lo
  // vigila check-i18n (scripts/i18n-hardcoded-baseline.json).
  assert.doesNotMatch(page, /const STATUS_LABELS: Record<string, string>/);
  assert.doesNotMatch(page, /const RATING_LABELS: Record<string, string>/);
});

test('valores clavados del catálogo (ES y EN), verbatim de los antiguos mapas', () => {
  assert.equal(es.labels.final, 'generada · pendiente de aprobación');
  assert.equal(es.labels.draftFailedAudit, 'borrador (auditoría no superada)');
  assert.equal(es.labels.quemaDeCaja, undefined); // quema_de_caja vive en researchShared.cashBurn.badge
  assert.equal(es.labels.insufficientData, undefined); // vive en research.memo.insufficientData
  assert.equal(en.labels.final, 'generated · pending approval');
  assert.equal(en.labels.unavailable, 'not available');
  assert.equal(en.labels.researchCandidate, 'research candidate');
  assert.equal(en.memo.ratingBuy, 'buy');
  assert.equal(en.memo.ratingSell, 'sell');
});

test('blockerLabel: firma con locale y etiquetas en i18n (research.valuationText.blockers.*)', () => {
  const src = readFileSync('lib/research/valuation-display.ts', 'utf8');
  assert.match(src, /export function blockerLabel\(id: string, locale: 'es' \| 'en' = 'es'\): string/);
  for (const [id, camel] of [
    ['traceable_wacc', 'traceableWacc'],
    ['forecast_is_not_the_driver', 'forecastIsNotTheDriver'],
    ['inferred_fcf_margin_target', 'inferredFcfMarginTarget'],
    ['scenario_set_missing', 'scenarioSetMissing'],
  ] as const) {
    assert.match(src, new RegExp(`${id}: 'research\\.valuationText\\.blockers\\.${camel}'`), id);
    assert.equal(typeof es.valuationText.blockers[camel], 'string', `es ${camel}`);
    assert.equal(typeof en.valuationText.blockers[camel], 'string', `en ${camel}`);
  }
});

test('las vistas pasan t y locale a label() y blockerLabel()', () => {
  assert.match(page, /label\(metric\.status, t, locale\)/);
  assert.match(page, /label\(valuation\.status \?\? 'unknown', t, locale\)/);
  assert.match(page, /blockers\.map\(\(id\) => blockerLabel\(id, locale\)\)/);
  assert.match(page, /label\(opportunity\.verdict\.label, t, locale\)/);
});
