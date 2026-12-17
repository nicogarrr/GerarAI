/**
 * Guarda de decimales crudos en UI: ninguna cifra visible sale con el
 * float/Decimal del backend tal cual («-0.804000 %», «123,12345678»,
 * «1.23e-7»). El texto del backend pasa por normalizeVisibleFormat
 * (acota 5+ decimales) y las pantallas formatean con lib/format.ts
 * (formatNumber/formatPercent/formatMoney), nunca interpolan el número
 * pelado junto a su unidad.
 *
 * Ejecución: node --experimental-strip-types --test scripts/decimales-crudos-guard.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { extname, join } from 'node:path';
// @ts-expect-error TS5097: la extensión explícita la exige node --experimental-strip-types.
import { formatRecordCellNumber, formatRecordCellText, normalizeVisibleFormat } from '../lib/format.ts';

describe('normalizeVisibleFormat acota decimales crudos', () => {
  it('porcentaje Decimal de 6 decimales a 2, con coma es-ES', () => {
    assert.equal(normalizeVisibleFormat('PnL medio -0.804000 %'), 'PnL medio -0,80 %');
    assert.equal(normalizeVisibleFormat('acierto 50.000000 %'), 'acierto 50,00 %');
    assert.equal(normalizeVisibleFormat('sube 12,345678 %'), 'sube 12,35 %');
  });

  it('importe con 5+ decimales según magnitud, miles agrupados', () => {
    assert.equal(normalizeVisibleFormat('total 1,234.567891 USD'), 'total 1.234,57 USD');
    assert.equal(normalizeVisibleFormat('precio 0.123456 USD'), 'precio 0,1235 USD');
    assert.equal(normalizeVisibleFormat('saldo 1234,567891 €'), 'saldo 1.234,57 €');
  });

  it('cifra pelada con 5+ decimales a 4, coma es-ES', () => {
    assert.equal(normalizeVisibleFormat('ratio 0.123456789'), 'ratio 0,1235');
    assert.equal(normalizeVisibleFormat('factor 1.234,56789'), 'factor 1.234,5679');
  });

  it('notación científica de una celda numérica a cifra legible en el locale activo', () => {
    assert.equal(formatRecordCellText('1.23e-7', 'es'), '0,000000123');
    assert.equal(formatRecordCellText('2.5e9', 'es'), '2.500.000.000');
    assert.equal(formatRecordCellText('1.23e-7', 'en'), '0.000000123');
    assert.equal(formatRecordCellText('2.5e9', 'en'), '2,500,000,000');
  });

  it('keeps signed values and case-sensitive currency and is stable on a second pass', () => {
    for (const [input, es, en] of [
      ['-2.5e-8', '-0,000000025', '-0.000000025'],
      ['+1.23e-7 GBp', '+0,000000123 GBp', '+0.000000123 GBp'],
      ['1.23e-7 GBP', '0,000000123 GBP', '0.000000123 GBP'],
      ['GBp 1.23e-7', 'GBp 0,000000123', 'GBp 0.000000123'],
      ['GBP 1.23e-7', 'GBP 0,000000123', 'GBP 0.000000123'],
      ['1.23e-7 %', '0,000000123 %', '0.000000123 %'],
      ['1.23e-7USD', '0,000000123USD', '0.000000123USD'],
      ['1.2e-20', '1,2E-20', '1.2E-20'],
      ['GBP 1.23e-3', 'GBP 0,0012', 'GBP 0.0012'],
      ['2.5e9 USD', '2.500.000.000 USD', '2,500,000,000 USD'],
      ['0e-7', '0', '0'],
    ]) {
      assert.equal(formatRecordCellText(input, 'es'), es, input);
      assert.equal(formatRecordCellText(input, 'en'), en, input);
      assert.equal(formatRecordCellText(es, 'es'), es, input);
      assert.equal(formatRecordCellText(en, 'en'), en, input);
    }
    assert.equal(formatRecordCellNumber(-2.5e-8, 'es'), '-0,000000025');
    assert.equal(formatRecordCellNumber(-2.5e-8, 'en'), '-0.000000025');
    assert.equal(formatRecordCellNumber(0), '0');
    assert.equal(formatRecordCellNumber(Infinity), '—');
  });

  it('leaves opaque source text, URL, code, clocks and prepared quantities alone', () => {
    const opaque = ['1.23e-700', '1.23e700', 'ABC-1.23e-7', '1.23456.7', '14:30:45.123456', 'modelo 1e5',
      'https://example.test/?amount=1.23e-7', 'https://example.test/releases/1.23e-7?lang=en',
      'error 1.23e-7, informe 2026-10-13', 'ABC 1.23e-7 GBp', '2026-10-13T14:30:45.123456Z'];
    for (const locale of ['es', 'en'] as const) {
      for (const raw of opaque) assert.equal(formatRecordCellText(raw, locale), raw);
    }
    assert.equal(formatRecordCellText('1,1734 USD', 'es'), '1,1734 USD');
    assert.equal(formatRecordCellText('1.1734 USD', 'en'), '1.1734 USD');
    assert.equal(formatRecordCellText('9,125 GBp', 'es'), '9,125 GBp');
  });

  it('no reinterpreta lo ambiguo ni lo ya legible', () => {
    // Versión, hora con fracción y modelo: no son cifras de UI.
    assert.equal(normalizeVisibleFormat('versión 1.23456.7'), 'versión 1.23456.7');
    assert.equal(normalizeVisibleFormat('a las 14:30:45.123456'), 'a las 14:30:45.123456');
    assert.equal(normalizeVisibleFormat('modelo 1e5'), 'modelo 1e5');
    // Precisión declarada de hasta 4 decimales se conserva.
    assert.equal(normalizeVisibleFormat('tipo 1,1734 USD'), 'tipo 1,1734 USD');
    assert.equal(normalizeVisibleFormat('sube 15,0 %'), 'sube 15,0 %');
    assert.equal(normalizeVisibleFormat('1.234 acciones'), '1.234 acciones');
  });
});

/** Interpolaciones de un número pelado junto a su unidad en JSX/plantilla. */
export function rawDecimalHits(source: string): string[] {
  const code = source.replace(/\/\*[\s\S]*?\*\//g, '').replace(/(^|[^:])\/\/[^\n]*/g, '$1');
  const hits: string[] = [];
  const patterns: RegExp[] = [
    // `${data.pnl_medio_pct} %` / `${value} €`: número pelado con unidad.
    /\$\{\s*[A-Za-z_$][\w$.?]*\}\s+(%|€)/g,
    // {s.probabilidad} % en texto JSX.
    /\{\s*[A-Za-z_$][\w$.?]*\}\s+%(?=[<\s·),])/g,
    // >{candidate.quantity}< : cantidad/probabilidad/% pelado como texto.
    />\s*\{\s*(?!(?:field)?[Ee]rrors?\.)[A-Za-z_$][\w$.?]*\.(quantity|probabilidad|[a-z_]*_pct)\s*\}\s*</g,
    // Hack de coma decimal sin agrupar miles ni locale.
    /\.toFixed\([^)]*\)\.replace\('\.',\s*','\)/g,
    // String(filing.tme_percent_manual): float pelado como texto visible
    // (la key de React no es texto: se excluye por el contexto previo).
    /(?<!key=\{)String\(\s*[A-Za-z_$][\w$.?]*?(percent|_pct|quantity|probabilidad)[\w$.?]*\)/g,
    // Precisión de flotante en pantalla (la tabla de precios llegó a 8).
    /maximumFractionDigits:\s*[89]\b/g,
  ];
  for (const pattern of patterns) {
    for (const match of code.matchAll(pattern)) {
      hits.push(match[0].replace(/\s+/g, ' ').trim());
    }
  }
  return hits;
}

/** Excepciones con motivo: la variable ya viene formateada. */
const ALLOW: Record<string, string> = {
  // `n` es fmt.formatNumber(...) dos líneas antes; solo añade la unidad.
  'components/market/MarketRegime.tsx': 'n ya formateado con formatNumber',
};

const walk = (dir: string, out: string[] = []): string[] => {
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry);
    if (statSync(full).isDirectory()) {
      if (entry !== 'liquid-glass') walk(full, out);
    } else if (extname(full) === '.tsx' && !/\.(test|spec)\.tsx$/.test(full)) out.push(full);
  }
  return out;
};

describe('pantallas sin decimales crudos', () => {
  it('detector: marca el número pelado y deja pasar el formateador', () => {
    assert.equal(rawDecimalHits('<dd>{`${data.pnl_medio_pct} %`}</dd>').length, 1);
    assert.equal(rawDecimalHits('<li>{s.probabilidad} %</li>').length, 1);
    assert.equal(rawDecimalHits('<td>{candidate.quantity}</td>').length, 1);
    assert.equal(rawDecimalHits("const a = `${x.toFixed(2).replace('.', ',')} %`;").length, 1);
    assert.equal(rawDecimalHits('<dd>{f.formatPercent(x, { digits: 2 })}</dd>').length, 0);
    assert.equal(rawDecimalHits('<td>{f.formatNumber(row.quantity, { maximumFractionDigits: 6 })}</td>').length, 0);
    assert.equal(rawDecimalHits('<div style={{ width: `${pct}%` }} />').length, 0);
    assert.equal(rawDecimalHits('<p key={String(scenario.shock_pct)}>x</p>').length, 0);
  });

  it('app y components sin interpolación cruda junto a la unidad', () => {
    const offenders: string[] = [];
    for (const root of ['app', 'components']) {
      for (const file of walk(root)) {
        const rel = file.split('\\').join('/');
        if (rel in ALLOW) continue;
        for (const hit of rawDecimalHits(readFileSync(file, 'utf8'))) {
          offenders.push(`${rel}: ${hit}`);
        }
      }
    }
    assert.deepEqual(offenders, [], `decimales crudos en UI:\n${offenders.join('\n')}`);
  });
});
