/**
 * Guarda de formato es-ES (auditoría formato): importe y divisa con
 * espacio, miles siempre agrupados, fecha dd/mm/aaaa, hora 24 h
 * Europe/Madrid, porcentaje con espacio y precisión macro acotada.
 * Ejecución: node --experimental-strip-types --test scripts/formato-es-guard.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';
import {
  createFormatters,
  formatClockTime,
  formatDateNumeric,
  formatMacroRate,
  formatMoney,
  formatNumber,
  formatPercent,
  formatYear,
  normalizeVisibleFormat,
  // @ts-expect-error TS5097: la extensión explícita la exige node --experimental-strip-types.
} from '../lib/format.ts';
// @ts-expect-error TS5097: la extensión explícita la exige node --experimental-strip-types.
import { dedupeEightKEntries, dedupeMacroEvents } from '../lib/calendar/macro-events-dedupe.ts';

const here = dirname(fileURLToPath(import.meta.url));
const root = join(here, '..');
const source = (relativePath: string): string => readFileSync(join(root, relativePath), 'utf8');

describe('formato es-ES canónico', () => {
  it('importe y divisa con espacio normal, nunca pegados ni con NBSP', () => {
    assert.equal(formatMoney(44.85, 'GBP'), '44,85 GBP');
    assert.equal(formatMoney(1234.5, 'EUR'), '1.234,50 €');
    assert.ok(!formatMoney(44.85, 'GBP').includes('\u00a0'));
    assert.ok(!/\d(GBP|USD|EUR|€|%)/.test(formatMoney(1234567.89, 'USD')));
  });

  it('miles siempre agrupados, también en 4 cifras', () => {
    assert.equal(formatNumber(1234), '1.234');
    assert.equal(formatNumber(1234567.89), '1.234.567,89');
    assert.equal(formatPercent(12.345, { fromRatio: false, digits: 1 }), '12,3 %');
  });

  it('fecha numérica dd/mm/aaaa y hora 24 h Europe/Madrid', () => {
    assert.equal(formatDateNumeric('2026-12-05'), '05/12/2026');
    assert.equal(formatClockTime('2:30 PM'), '14:30');
    assert.equal(formatClockTime('12:05 AM'), '00:05');
    assert.equal(formatClockTime('8:30'), '08:30');
    assert.equal(formatClockTime('2026-12-15T13:30:00Z'), '14:30');
    assert.equal(formatClockTime('2:30 PM', undefined, 'en'), '2:30 PM');
    const fmt = createFormatters('es');
    assert.equal(fmt.formatUserDateTime('2026-12-15T13:30:00Z'), '15 dic 2026, 14:30');
    assert.ok(!/\b(AM|PM)\b/.test(fmt.formatUserDateTime('2026-12-15T13:30:00Z')));
  });

  it('precisión macro acotada a 2 decimales', () => {
    assert.equal(formatMacroRate(10.2500000001), '10,25 %');
    assert.equal(formatMacroRate(4.3, { minDigits: 2 }), '4,30 %');
    assert.equal(formatMacroRate(6.4), '6,4 %');
    assert.equal(formatMacroRate(null), 'N/D');
  });

  it('texto del backend normalizado sin reinterpretar cifras', () => {
    assert.equal(normalizeVisibleFormat('44,85GBP'), '44,85 GBP');
    assert.equal(normalizeVisibleFormat('sube 15,0% a las 2:30 PM'), 'sube 15,0 % a las 14:30');
    assert.equal(normalizeVisibleFormat('12/25/2026'), '25/12/2026');
    // Ambiguo (podría ser dd/mm): no se toca.
    assert.equal(normalizeVisibleFormat('05/12/2026'), '05/12/2026');
    assert.equal(normalizeVisibleFormat('44.85GBP', 'en'), '44.85GBP');
  });

  it('meses en inglés, importes en-US y años sin agrupar', () => {
    assert.equal(normalizeVisibleFormat('December 15, 2026'), '15 dic 2026');
    assert.equal(normalizeVisibleFormat('15 December 2026'), '15 dic 2026');
    assert.equal(normalizeVisibleFormat('December 2026'), 'diciembre de 2026');
    assert.equal(normalizeVisibleFormat('44.85 GBP'), '44,85 GBP');
    assert.equal(normalizeVisibleFormat('$1,234.56'), '1.234,56 US$');
    assert.equal(normalizeVisibleFormat('1,234.56 USD'), '1.234,56 USD');
    assert.equal(normalizeVisibleFormat('sube 15.0%'), 'sube 15,0 %');
    assert.equal(normalizeVisibleFormat('15 dic 2.026'), '15 dic 2026');
    // Ambiguo: miles es-ES suelto y versiones no se reinterpretan.
    assert.equal(normalizeVisibleFormat('1.234 acciones'), '1.234 acciones');
    assert.equal(formatYear(2026), '2026');
    assert.equal(formatYear('2026'), '2026');
    assert.equal(formatYear(null), 'N/D');
  });

  it('instante ISO con zona en hora de Madrid, nunca UTC crudo', () => {
    assert.equal(normalizeVisibleFormat('2026-12-15T13:30:00Z'), '15 dic 2026, 14:30');
  });
});

describe('duplicados macro y 8-K', () => {
  it('la misma publicación por dos fuentes se pinta una vez, con hora', () => {
    const base = { kind: 'bls', date: '2026-12-16', time_et: null, title: 'IPC de EE. UU. (inflación)', detail: null, source_url: 'https://a' };
    const events = dedupeMacroEvents([
      base,
      { ...base, kind: 'fed', time_et: '8:30', title: 'ipc de ee uu inflacion', detail: 'Dato mensual' },
      // Mismo título a otra hora: es otro evento, no un duplicado.
      { ...base, time_et: '14:00' },
    ]);
    assert.equal(events.length, 2);
    assert.equal(events[0].time_et, '8:30');
    assert.equal(events[0].detail, 'Dato mensual');
  });

  it('el mismo 8-K servido dos veces se pinta una vez', () => {
    const entry = { document_id: 1, ticker: 'MSFT', filed_at: '2026-12-15', source_url: 'https://sec/1', items: [{ code: '2.02' }] };
    const entries = dedupeEightKEntries([
      entry,
      { ...entry, document_id: 2 },
      { ...entry, document_id: 3, source_url: 'https://sec/2' },
    ]);
    assert.deepEqual(entries.map((e) => e.document_id), [1, 3]);
  });
});

describe('pantallas auditadas sin formato crudo', () => {
  it('sin toLocaleString/toLocaleDateString sueltos en las pantallas tocadas', () => {
    for (const file of [
      'components/research/CompanyPaperTrades.tsx',
      'components/proPicks/RadarGlobalView.tsx',
    ]) {
      assert.ok(!source(file).includes('toLocale'), `${file} debe usar lib/format.ts`);
    }
  });

  it('macro: sin precisiones de 3+ decimales ni fechas ISO crudas', () => {
    const page = source('app/(root)/macro-calendar/page.tsx');
    assert.ok(!/maximumFractionDigits: [3-9]/.test(page), 'precisión macro máxima 2 decimales');
    const panel = source('components/markets/OfficialMacroPanel.tsx');
    assert.ok(panel.includes('formatMacroRate'), 'panel macro con el formateador canónico');
    assert.ok(!panel.includes('>{item.observed}</time>'), 'periodo observado formateado');
    assert.ok(!panel.includes('>{item.datasetUpdated}</time>'), 'actualización formateada');
    assert.ok(source('components/calendar/MacroEventRow.tsx').includes('formatClockTime'));
  });

  it('13F: la clase se pinta legible, no el código SEC crudo', () => {
    assert.ok(source('app/(root)/ownership/page.tsx').includes('holdingClassLabel(row.title_of_class'));
    assert.ok(source('app/(root)/inversores/_components/Portfolio.tsx').includes('holdingClassLabel(row.title_of_class'));
  });
});
