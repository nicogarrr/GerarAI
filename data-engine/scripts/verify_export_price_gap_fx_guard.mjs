// Prueba de resultado del SQL exacto de export_price_gap_30d.sql con filas
// sinteticas, en PostgreSQL local embebido (PGlite). Sin red, sin servicios,
// sin coste. Si PGlite no esta instalado, termina con SKIP explicito (exit 0)
// para no introducir una dependencia obligatoria en el repo.
//
// Uso: node data-engine/scripts/verify_export_price_gap_fx_guard.mjs
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';

let PGlite;
try {
  ({ PGlite } = await import('@electric-sql/pglite'));
} catch {
  console.log('SKIP: @electric-sql/pglite no instalado; prueba de resultado no ejecutada');
  process.exit(0);
}

const here = dirname(fileURLToPath(import.meta.url));
const full = readFileSync(join(here, 'export_price_gap_30d.sql'), 'utf8');
const match = full.match(/WITH fx_codes[\s\S]*?\) TO STDOUT/);
if (!match) {
  console.error('FAIL: no se encontro el bloque WITH fx_codes ... TO STDOUT en el SQL');
  process.exit(1);
}
const sql = match[0].replace(') TO STDOUT', '');

const db = new PGlite();
await db.exec(`CREATE TABLE companies (id int, ticker text, exchange text, company_type text, currency text, isin text, delisted_at timestamptz, listing_note text);
CREATE TABLE market_prices (company_id int, date date, close numeric, source text, updated_at timestamptz);`);

const rows = [
  // [id, ticker, exchange, company_type, currency, isin, esperado]
  [1, 'EUR.USD', 'UNKNOWN', 'unknown', 'USD', null, false],       // FX inequivoco
  [2, ' eur.usd ', null, null, 'USD', null, false],               // espacios + minusculas
  [3, '\tGBP.JPY\n', '', '', 'USD', null, false],                 // tabulaciones y salto
  [4, 'EUR.USD', 'IBKR', 'standard', 'USD', null, true],          // conflicto: bolsa/tipo explicitos
  [5, 'EUR.USD', 'UNKNOWN', 'unknown', 'USD', 'NL0011872650', true], // conflicto: ISIN presente
  [6, 'EUR.EUR', 'UNKNOWN', 'unknown', 'USD', null, true],        // mismo codigo dos veces
  [7, 'ABC.USD', 'UNKNOWN', 'unknown', 'USD', null, true],        // ABC no es ISO 4217
  [8, 'BRK.B', 'NYSE', 'standard', 'USD', null, true],            // accion valida con punto
  [9, 'CGEO.L', 'LONDON STOCK EXCHANGE', 'standard', 'GBX', null, true], // accion valida con punto
  [10, 'BFIT', 'UNKNOWN', 'standard', 'EUR', 'NL0011872650', true],    // cruce legitimo Basic-Fit
];
for (const [id, ticker, exchange, ctype, currency, isin] of rows) {
  await db.query('INSERT INTO companies VALUES ($1,$2,$3,$4,$5,$6,NULL,NULL)',
    [id, ticker, exchange, ctype, currency, isin]);
}

const res = await db.query(sql);
const included = new Set(res.rows.map((r) => r.company_id));
const failures = rows.filter(([id, , , , , , expected]) => included.has(id) !== expected);
await db.close();
if (failures.length) {
  console.error('FAIL: filas con resultado inesperado:', failures.map((f) => f[0]).join(', '));
  process.exit(1);
}
console.log(`PASS: ${rows.length} filas sinteticas, exclusion FX y conflictos segun contrato`);
