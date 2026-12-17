import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

test('colecciones: plural correcto y separador nombre-contador', () => {
  const page = readFileSync('app/(root)/knowledge/page.tsx', 'utf8');
  const esK = JSON.parse(readFileSync('lib/i18n/messages/es/knowledge.json', 'utf8'));
  assert.ok(page.includes("count === 1 ? t('knowledge.documentsCount.one', { count: formatNumber(count, { maximumFractionDigits: 0 }, undefined, locale) }) : t('knowledge.documentsCount.other', { count: formatNumber(count, { maximumFractionDigits: 0 }, undefined, locale) })"), 'el contador singulariza «1 documento» y formatea miles como la cifra principal');
  assert.equal(esK.documentsCount.one, '{count} documento');
  assert.equal(esK.documentsCount.other, '{count} documentos');
  assert.ok(page.includes('· {count === 1 ? t('), 'separador visible entre nombre y contador');
  assert.ok(!page.includes('length} documentos en esta vista'), 'no queda el plural fijo');
  // Reconciliación 56/57 y 2.211/2.212: pie con el total de colecciones
  // y fila «Sin colección» que cierra la suma de documentos.
  assert.equal(esK.stats.collectionsCaptionOne, '{total} en total · {empty} vacía');
  assert.equal(esK.stats.collectionsCaptionOther, '{total} en total · {empty} vacías');
  assert.ok(page.includes('unassignedDocuments'), 'documentos sin colección calculados');
  assert.ok(page.includes("t('knowledge.noCollection')"), 'fila «Sin colección» visible');
  assert.ok(page.includes('min-w-0 break-words'), 'nombres largos no se cortan ni empujan el contador');
});
