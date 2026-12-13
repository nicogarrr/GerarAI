import assert from 'node:assert/strict';
import { readdirSync, readFileSync } from 'node:fs';
import { resolve, sep } from 'node:path';
import { test } from 'node:test';
import { compactEnglish } from './i18n-compact-en.mjs';
// @ts-expect-error TS5097: node --experimental-strip-types needs the extension.
import { I18N_AREAS, getMessages } from '../lib/i18n/messages/index.ts';

test('compact English accepts a native directory with or without a trailing separator', () => {
  const directory = resolve('lib', 'i18n', 'messages');
  const expected = compactEnglish();
  assert.equal(compactEnglish(directory), expected);
  assert.equal(compactEnglish(directory + sep), expected);
});

test('compact English generation is deterministic', () => {
  // Generar dos veces (mismo proceso y mismo contenido de partida) debe dar
  // byte a byte lo mismo: sin timestamps, sin orden dependiente del FS.
  assert.equal(compactEnglish(), compactEnglish());
});

test('compact English is merge-friendly: one sorted area per line', () => {
  // Antes el fichero era una única línea de ~329 KB: cualquier cambio en
  // cualquier área chocaba en el merge con cualquier otro cambio. Con una
  // línea por área, dos ramas que tocan áreas distintas fusionan limpias.
  const compact = readFileSync('lib/i18n/messages/en.compact.json', 'utf8');
  const lines = compact.trimEnd().split('\n');
  assert.equal(lines[0], '{');
  assert.equal(lines.at(-1), '}');
  const areaLines = lines.slice(1, -1);
  // Una línea por área del directorio es/ (incluye áreas fuera de
  // I18N_AREAS, como labels o shorts, que el generador también compacta).
  const expectedAreas = readdirSync('lib/i18n/messages/es').filter((f) => f.endsWith('.json')).length;
  assert.equal(areaLines.length, expectedAreas);
  const areas = areaLines.map((line) => JSON.parse(`{${line.replace(/,$/, '')}}`));
  const names = areas.map((entry) => Object.keys(entry)[0]);
  assert.deepEqual(names, [...names].sort());
  assert.deepEqual(JSON.parse(compact), JSON.parse(compactEnglish()));
});

test('compact English is current and smaller than duplicate key trees', () => {
  const compact = readFileSync('lib/i18n/messages/en.compact.json', 'utf8');
  assert.equal(compact, compactEnglish());
  const sourceBytes = I18N_AREAS.reduce((n, area) => n + Buffer.byteLength(JSON.stringify(
    JSON.parse(readFileSync(`lib/i18n/messages/en/${area}.json`, 'utf8')))), 0);
  assert.ok(Buffer.byteLength(compact) < sourceBytes * 0.85);
});

test('every English key and placeholder retains its exact source text', () => {
  for (const area of I18N_AREAS) {
    const expected = JSON.parse(readFileSync(`lib/i18n/messages/en/${area}.json`, 'utf8'));
    // JSON serialization removes missing leaves, as source dictionaries do.
    assert.deepEqual(JSON.parse(JSON.stringify(getMessages('en')[area])), expected, area);
  }
});
