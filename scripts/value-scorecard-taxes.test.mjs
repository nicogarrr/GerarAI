/** node --test scripts/value-scorecard-taxes.test.mjs */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { mkdtempSync, readFileSync, writeFileSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';

const script = new URL('./value-scorecard.mjs', import.meta.url).pathname;
const base = JSON.parse(readFileSync(new URL('../docs/value/metrics-2026-12-01.json', import.meta.url), 'utf8'));

function scorecard(metrics) {
  const dir = mkdtempSync(path.join(os.tmpdir(), 'value-taxes-'));
  const file = path.join(dir, 'metrics-2026-12-02.json');
  writeFileSync(file, JSON.stringify(metrics));
  return JSON.parse(execFileSync(process.execPath, [script, '--metrics', file, '--json'], { encoding: 'utf8' }));
}

function scorecardText(metrics) {
  const dir = mkdtempSync(path.join(os.tmpdir(), 'value-taxes-'));
  const file = path.join(dir, 'metrics-2026-12-02.json');
  writeFileSync(file, JSON.stringify(metrics));
  return execFileSync(process.execPath, [script, '--metrics', file], { encoding: 'utf8' });
}

describe('valor fiscal [estimado] del scorecard', () => {
  it('sin bloque taxes no se emite sección: no se inventan datos', () => {
    const out = scorecard(base);
    assert.equal(out.taxes, null);
  });

  it('las partes firmes salen solo de datos reales y las estimadas llevan supuestos visibles', () => {
    const m = structuredClone(base);
    m.taxes = {
      reports_complete: 1,
      double_tax_deduction_eur_year: 123.45,
      excess_reclaimable_eur_year: 67,
      modelo720_drafts_above_threshold: 1,
      manual_review_flags: 4,
    };
    const out = scorecard(m);
    assert.equal(out.taxes.label, '[estimado]');
    assert.equal(out.taxes.firm_eur_year.double_tax_deduction, 123.45);
    assert.equal(out.taxes.firm_eur_year.excess_reclaimable_at_source, 67);
    // Estimadas con los supuestos por defecto: gestor 60; sanción 5 % × 1500 = 75;
    // fricción 4 flags × 15 min × 25 €/h = 25 (negativa).
    assert.equal(out.taxes.estimated_eur_year.gestor_avoided, 60);
    assert.equal(out.taxes.estimated_eur_year.sanction_720_avoided, 75);
    assert.equal(out.taxes.estimated_eur_year.review_friction, -25);
    assert.equal(out.taxes.errors_detected_flags, 4);
    assert.equal(out.taxes.assumptions.gestor_fee_eur_year, 60);
    assert.equal(out.taxes.assumptions.sanction_expected_eur, 1500);
  });

  it('campo firme ausente se reporta como sin medir (null), nunca como €0.00 firme', () => {
    const m = structuredClone(base);
    m.taxes = { reports_complete: 1 };
    const out = scorecard(m);
    assert.equal(out.taxes.firm_eur_year.double_tax_deduction, null);
    assert.equal(out.taxes.firm_eur_year.excess_reclaimable_at_source, null);
    assert.equal(out.taxes.errors_detected_flags, null);
  });

  it('sin informe completo ni 720 no hay gestor ni sanción estimados', () => {
    const m = structuredClone(base);
    m.taxes = { reports_complete: 0, modelo720_drafts_above_threshold: 0, manual_review_flags: 0 };
    const out = scorecard(m);
    assert.equal(out.taxes.estimated_eur_year.gestor_avoided, 0);
    assert.equal(out.taxes.estimated_eur_year.sanction_720_avoided, 0);
    assert.equal(out.taxes.estimated_eur_year.review_friction, 0);
  });

  it('los supuestos se pueden sobrescribir desde el JSON medido', () => {
    const m = structuredClone(base);
    m.taxes = {
      reports_complete: 1,
      modelo720_drafts_above_threshold: 1,
      assumptions: { gestor_fee_eur_year: 120, sanction_expected_eur: 3000 },
    };
    const out = scorecard(m);
    assert.equal(out.taxes.estimated_eur_year.gestor_avoided, 120);
    assert.equal(out.taxes.estimated_eur_year.sanction_720_avoided, 150);
    assert.equal(out.taxes.assumptions.gestor_fee_eur_year, 120);
    assert.equal(out.taxes.assumptions.hourly_value_eur, 25);
  });

  it('el valor fiscal no mueve la nota 0-100 ni los totales €/mes', () => {
    const without = scorecard(base);
    const m = structuredClone(base);
    m.taxes = {
      reports_complete: 5,
      double_tax_deduction_eur_year: 999,
      excess_reclaimable_eur_year: 999,
      modelo720_drafts_above_threshold: 1,
      manual_review_flags: 10,
    };
    const withTaxes = scorecard(m);
    assert.equal(withTaxes.score, without.score);
    assert.deepEqual(withTaxes.dimensions, without.dimensions);
    assert.equal(withTaxes.value.gross_eur_month, without.value.gross_eur_month);
    assert.equal(withTaxes.value.net_after_price_eur_month, without.value.net_after_price_eur_month);
    assert.equal(withTaxes.value.cents_session, without.value.cents_session);
  });

  it('la salida de texto muestra «sin medir» en las líneas firmes ausentes', () => {
    const m = structuredClone(base);
    m.taxes = { reports_complete: 1, modelo720_drafts_above_threshold: 1 };
    const out = scorecardText(m);
    assert.match(out, /Valor fiscal \[estimado\]/);
    assert.match(out, /0588 \(firme\)\s+sin medir/);
    assert.match(out, /reclamar origen \(firme\)\s+sin medir/);
    assert.match(out, /errores detectados\s+sin medir/);
    // Ninguna línea firme puede degenerar en un cero o un NaN aparentemente medido.
    assert.doesNotMatch(out, /0588 \(firme\).*€/);
    assert.doesNotMatch(out, /NaN|undefined/);
    // Las estimadas sí se calculan con sus supuestos.
    assert.match(out, /gestor evitado\s+€60\.00 \/año \[estimado\]/);
  });

  it('la salida de texto muestra los importes firmes cuando existen datos', () => {
    const m = structuredClone(base);
    m.taxes = {
      reports_complete: 1,
      double_tax_deduction_eur_year: 123.45,
      excess_reclaimable_eur_year: 67,
      manual_review_flags: 4,
    };
    const out = scorecardText(m);
    assert.match(out, /0588 \(firme\)\s+€123\.45 \/año/);
    assert.match(out, /reclamar origen \(firme\)\s+€67\.00 \/año/);
    assert.match(out, /errores detectados\s+4 flags/);
    // Dentro de la sección fiscal no queda ningún «sin medir» (hay otras
    // secciones del scorecard donde «sin medir» es legítimo y preexistente).
    const fiscal = out.slice(out.indexOf('Valor fiscal'));
    assert.doesNotMatch(fiscal, /sin medir/);
  });

  it('sin bloque taxes la salida de texto no tiene sección fiscal', () => {
    assert.doesNotMatch(scorecardText(base), /Valor fiscal/);
  });
});
