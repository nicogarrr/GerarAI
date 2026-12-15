import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

// Ficha integral: cobertura/trazabilidad tras la decisión, comparables
// enlazados y legibles, documentos con trazabilidad explícita y evidencia
// antes que el formulario de importación. Sin duplicados: las capas
// faltantes, «por dónde seguir» y el motivo de valorabilidad vivían en tres
// sitios del Resumen (mitad, tras el foso y al final).

const page = readFileSync('app/(root)/research/[ticker]/page.tsx', 'utf8');
const documentsList = readFileSync('components/research/DocumentsList.tsx', 'utf8');
const es = JSON.parse(readFileSync('lib/i18n/messages/es/research.json', 'utf8'));
const en = JSON.parse(readFileSync('lib/i18n/messages/en/research.json', 'utf8'));

test('cobertura y trazabilidad van tras la decisión, una sola vez', () => {
  const positionAt = page.indexOf('<CompanyPositionPanel');
  const coverageAt = page.indexOf("title={t('research.fichaCoverageTitle')}");
  const dividendsAt = page.indexOf('<DividendSnapshotWithKeyStats', coverageAt);
  assert.ok(positionAt > -1 && coverageAt > positionAt && dividendsAt > coverageAt);
  assert.equal(page.split('researchValuabilityReason(snapshot)').length - 1, 1);
  assert.equal(page.split('snapshot.research_health.missing').length - 1, 1);
  assert.doesNotMatch(page, /fichaWhereNext/);
  assert.doesNotMatch(page, /xl:grid-cols-5/);
});

test('los seis saltos incluyen comparables, documentos, fuentes y cambios', () => {
  for (const suffix of [
    '?view=valoracion#modelo',
    '#oportunidad',
    '#comparables',
    '?view=fuentes#documentos',
    '?view=fuentes#fuentes',
    '?view=fuentes#cambios',
  ]) {
    assert.ok(page.includes(`'${suffix}'`), suffix);
  }
  assert.match(page, /grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-6/);
});

test('comparables: chips enlazados, sin paneles vacíos, texto legible', () => {
  assert.match(page, /aria-current=\{peer\.is_target \? 'page' : undefined\}/);
  assert.match(page, /Object\.keys\(peers\.comparison\?\.benchmarks \?\? \{\}\)\.length > 0/);
  assert.match(page, /peers\.analysis\?\.methodology \|\| \(peers\.analysis\?\.insufficient_data/);
  assert.doesNotMatch(page, /fichaPeerTarget[\s\S]{0,200}text-xs/);
});

test('documentos: evidencia primero, importación al final', () => {
  // Forma vigente: la sección (research.fichaSecDocumentos) se define en el
  // índice; el orden se verifica dentro de buildDocumentsContent.
  const docsAt = page.indexOf('const buildDocumentsContent');
  const depthAt = page.indexOf("title={t('research.dataDepth.title')}");
  const addAt = page.indexOf('data-testid="add-source"');
  assert.ok(docsAt > -1 && depthAt > docsAt && addAt > depthAt);
});

test('DocumentsList declara la trazabilidad y busca al desplegar', () => {
  assert.match(documentsList, /documentsList\.withSourceLink/);
  assert.match(documentsList, /documentsList\.withoutSourceLink/);
  assert.match(documentsList, /documentsList\.noSourceLink/);
  assert.match(documentsList, /\{expanded \? \(/);
  assert.doesNotMatch(documentsList, /expanded && documents\.length > PAGE/);
});

test('claves nuevas con paridad es/en', () => {
  for (const key of [
    'fichaNextSources',
    'fichaNextChanges',
    'fichaCoverageTitle',
    'fichaCoverageDesc',
    'fichaCoverageNoMissing',
  ]) {
    assert.equal(typeof es[key], 'string', `es ${key}`);
    assert.equal(typeof en[key], 'string', `en ${key}`);
  }
  for (const key of ['withSourceLink', 'withoutSourceLink', 'noSourceLink']) {
    assert.equal(typeof es.documentsList[key], 'string', `es documentsList.${key}`);
    assert.equal(typeof en.documentsList[key], 'string', `en documentsList.${key}`);
  }
});
