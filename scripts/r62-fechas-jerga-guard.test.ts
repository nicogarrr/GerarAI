/**
 * Guard r62: fechas/jerga/N/D/formato es-ES en pantallas principales.
 * As-of único en Mercados, atribución tras la (i), N/D con motivo
 * visible, año sin separador e importes es-ES sin reinterpretar cifras.
 * Ejecución: node --experimental-strip-types --test scripts/r62-fechas-jerga-guard.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';
// @ts-expect-error TS5097: la extensión explícita la exige node --experimental-strip-types.
import { createFormatters, normalizeVisibleFormat } from '../lib/format.ts';
// @ts-expect-error TS5097: la extensión explícita la exige node --experimental-strip-types.
import { formatPriceProvenance } from '../lib/market/price-provenance.ts';

const here = dirname(fileURLToPath(import.meta.url));
const root = join(here, '..');
const source = (relativePath: string): string => readFileSync(join(root, relativePath), 'utf8');

describe('texto del backend en es-ES', () => {
  it('fechas ISO peladas y periodos, sin inventar días imposibles', () => {
    assert.equal(normalizeVisibleFormat('cierre 2026-12-15'), 'cierre 15 dic 2026');
    assert.equal(normalizeVisibleFormat('periodo 2026-12'), 'periodo diciembre de 2026');
    assert.equal(normalizeVisibleFormat('2026-02-31'), '2026-02-31');
    assert.equal(normalizeVisibleFormat('2026-12-15T13:30:00Z'), '15 dic 2026, 14:30');
  });

  it('hora Madrid 24 h también con segundos AM/PM', () => {
    assert.equal(normalizeVisibleFormat('a las 2:30:45 PM'), 'a las 14:30:45');
    assert.equal(normalizeVisibleFormat('12:05:09 AM'), '00:05:09');
  });

  it('importes en-US con miles sin decimal y año sin agrupar', () => {
    assert.equal(normalizeVisibleFormat('$1,234'), '1.234 US$');
    assert.equal(normalizeVisibleFormat('1,234 USD'), '1.234 USD');
    assert.equal(normalizeVisibleFormat('$44'), '$44');
    assert.equal(normalizeVisibleFormat('15/12/2.026'), '15/12/2026');
    const { formatYear } = createFormatters('es');
    assert.ok(formatYear, 'createFormatters debe ligar formatYear');
    assert.equal(formatYear(2026), '2026');
    assert.equal(formatYear(null), 'N/D');
  });

  it('procedencia: medianoche en 24 h y día imposible sin fecha', () => {
    const midnight = formatPriceProvenance({ source: 'yfinance', timestamp: Date.parse('2026-12-14T23:30:00Z') / 1000 });
    assert.ok(midnight && !midnight.includes('24:'), midnight ?? 'sin procedencia');
    assert.equal(formatPriceProvenance({ date: '2026-02-31' }), null);
    assert.equal(formatPriceProvenance({ source: 'provider_unavailable_code' }), null);
  });
});

describe('pantallas principales sin crudo', () => {
  it('Mercados: as-of único y fuente legible, sin fecha/fuente crudas por fila', () => {
    const page = source('app/(root)/mercados/page.tsx');
    assert.ok(page.includes('singleAsOf'), 'as-of único declarado una vez');
    assert.ok(!page.includes("{' · '}{item.date}"), 'fecha ISO cruda por fila');
    assert.ok(!page.includes('{item.source}'), 'fuente cruda en inglés por fila');
    assert.ok(page.includes('formatUserDate(item.date)'), 'fecha mezclada formateada por fila');
  });

  it('macro oficial: atribución y fechas de conjunto tras la (i)', () => {
    const panel = source('components/markets/OfficialMacroPanel.tsx');
    assert.ok(panel.includes('<InfoTip'), 'detalle tras la (i)');
    assert.ok(panel.includes('SOURCE_NAME_KEYS'), 'nombre corto legible de la fuente');
    assert.ok(!panel.includes('>{attribution}</a>'), 'atribución en inglés como titular');
    assert.ok(panel.includes('formatYear'), 'año cerrado sin separador');
  });

  it('cotizaciones: N/D con motivo visible, no solo sr-only', () => {
    const panel = source('components/markets/LiveMarketsPanel.tsx');
    assert.ok(!panel.includes('<span className="sr-only">{t(\'markets.live.noQuote\')}</span>'));
    assert.ok(panel.includes("t('markets.live.noQuote')"));
  });

  it('calendario: el día lleva año sin separador', () => {
    assert.ok(source('components/calendar/CalendarEvents.tsx').includes("month: 'long', year: 'numeric'"));
  });
});
