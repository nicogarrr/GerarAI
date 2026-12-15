/**
 * El pie del calendario 8-K solo promete extractos cuando los hay.
 * Ejecutar: node --experimental-strip-types --test scripts/macro-calendar-8k-pie-guard.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
// @ts-expect-error TS5097: la extensión explícita la exige node --experimental-strip-types.
import { eightKExcerptCoverage } from '../lib/calendar/eight-k-text.ts';

const page = readFileSync('app/(root)/macro-calendar/page.tsx', 'utf8');
const esMacro = JSON.parse(readFileSync('lib/i18n/messages/es/calendar.json', 'utf8')).macro;
const item = { code: '2.02', title: 'Resultados', official_title: null, excerpts: [] };
const declared = { status: 'insufficient_data' as const, reason: 'Sin texto completo.', items: [item] };
const quoted = { status: 'ready' as const, items: [{ ...item, excerpts: [{ chunk_id: 1, text: 'Revenue' }] }] };

describe('Calendario macro: el pie de 8-K refleja si hay extractos', () => {
  it('no repite la ausencia ya explicada en cada tarjeta ni añade un pie a una lista vacía', () => {
    assert.equal(eightKExcerptCoverage([]), null);
    assert.equal(eightKExcerptCoverage(Array(5).fill(declared)), null);
    assert.equal(eightKExcerptCoverage([declared, { ...declared, reason: 'Sin apartados legibles.' }]), null);
  });

  it('distingue citas reales de apartados declarados o en blanco', () => {
    assert.equal(eightKExcerptCoverage([quoted, quoted]), 'all');
    assert.equal(eightKExcerptCoverage([quoted, declared]), 'some');
    assert.equal(eightKExcerptCoverage([{ ...quoted, items: [{ ...item, excerpts: [{ chunk_id: 1, text: ' ' }] }] }]), 'none');
  });

  it('mantiene un pie neutro si alguna tarjeta sin citas no explica el motivo', () => {
    assert.equal(eightKExcerptCoverage([declared, { ...declared, reason: ' ' }]), 'none');
    assert.equal(eightKExcerptCoverage([{ ...quoted, items: [] }]), 'none');
    assert.match(esMacro.excerptsNone, /^Sin extractos en esta página\..*SEC/);
  });

  it('la página usa la cobertura y distingue los tres textos en el diccionario', () => {
    // Forma vigente: variable local extraída.
    assert.match(page, /eightKExcerptCoverage\(digestItems\)/);
    assert.ok(page.includes('calendar.macro.excerptsAll'));
    assert.equal(esMacro.excerptsAll, 'Extractos literales del 8-K, en inglés. Sin cifras recalculadas.');
    assert.ok(page.includes('calendar.macro.excerptsSome'));
    assert.match(esMacro.excerptsSome, /cuando el texto completo está disponible/);
    assert.ok(page.includes('calendar.macro.excerptsNone'));
  });
});
