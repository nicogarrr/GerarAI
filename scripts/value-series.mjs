#!/usr/bin/env node
/**
 * Serie temporal del scorecard de valor (docs/value/README.md).
 *
 * Calcula el scorecard de cada docs/value/metrics-AAAA-MM-DD.json (con
 * value-scorecard.mjs --json, la única fuente de la fórmula) y escribe
 * docs/value/series.json con una fila por fecha y el delta contra la fila
 * anterior. No inventa datos: una fecha sin JSON medido no tiene fila.
 *
 * Uso:
 *   node scripts/value-series.mjs            # escribe docs/value/series.json y la imprime
 *   node scripts/value-series.mjs --check    # sale 1 si series.json no coincide con los JSON
 *   node scripts/value-series.mjs --dir DIR  # otro directorio (tests)
 */
import { execFileSync } from 'node:child_process';
import { readdirSync, readFileSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const args = process.argv.slice(2);
const dirIndex = args.indexOf('--dir');
const dir = path.resolve(dirIndex >= 0 && args[dirIndex + 1] ? args[dirIndex + 1] : 'docs/value');
const check = args.includes('--check');

export function buildSeries(directory) {
  const files = readdirSync(directory).filter((f) => /^metrics-\d{4}-\d{2}-\d{2}\.json$/.test(f)).sort();
  const rows = files.map((file) => {
    const out = execFileSync(
      process.execPath,
      [path.join(here, 'value-scorecard.mjs'), '--metrics', path.join(directory, file), '--json'],
      { encoding: 'utf8' },
    );
    const r = JSON.parse(out);
    const raw = JSON.parse(readFileSync(path.join(directory, file), 'utf8'));
    return {
      as_of: r.as_of,
      score: r.score,
      dimensions: r.dimensions,
      cents_session: r.value.cents_session,
      gross_eur_month: r.value.gross_eur_month,
      first_thesis_generation_seconds: raw.tenant?.first_thesis_generation_seconds ?? null,
      user_coverage_pct: r.user_coverage_pct ?? { new_user: null, owner: null },
    };
  });
  return rows.map((row, i) => {
    if (i === 0) return { ...row, delta: null };
    const prev = rows[i - 1];
    const round = (n) => Number(n.toFixed(2));
    return {
      ...row,
      delta: {
        vs: prev.as_of,
        score: round(row.score - prev.score),
        cents_session: round(row.cents_session - prev.cents_session),
        dimensions: Object.fromEntries(
          Object.keys(row.dimensions).map((k) => [k, round(row.dimensions[k] - (prev.dimensions[k] ?? 0))]),
        ),
      },
    };
  });
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const text = `${JSON.stringify({ series: buildSeries(dir) }, null, 2)}\n`;
  const target = path.join(dir, 'series.json');
  if (check) {
    let current = '';
    try { current = readFileSync(target, 'utf8'); } catch { /* ausente */ }
    if (current !== text) {
      console.error('docs/value/series.json desactualizado: ejecuta node scripts/value-series.mjs');
      process.exit(1);
    }
  } else {
    writeFileSync(target, text);
  }
  process.stdout.write(text);
}
