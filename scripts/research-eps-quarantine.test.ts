import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
// @ts-expect-error Node strip-types requires the explicit TS extension.
import { factDisplayAudit } from '../lib/research/fact-display-audit.ts';
const bad = { metric: 'eps_diluted', unit: 'USD/share', period: '2020-03-31:Q1', value: '17600000.000000' };
test('audited ASTS Q1 2020 anomaly is quarantined without guessing corrected EPS', () => {
  assert.match(factDisplayAudit('ASTS', bad)!, /linaje/);
  assert.equal(factDisplayAudit('ASTS', {...bad, value: '-0.39'}), null);
  assert.equal(factDisplayAudit('ASTS', {...bad, value: '0'}), null);
  // #9304: la cuarentena ya no es específica de ASTS — un BPA de magnitud
  // absurda sin linaje de filing verificable se cuarentena en cualquier ticker
  // (doctrina: avisar en vez de esconder). Valores plausibles (-0.39, 0) pasan.
  assert.match(factDisplayAudit('OTHER', bad)!, /linaje/);
  assert.equal(factDisplayAudit('ASTS', {...bad, metric: 'net_income'}), null);
});
test('EPS dimensional mismatch is not displayed as a valid figure', () => {
  assert.match(factDisplayAudit('ASTS', {...bad, unit: 'USD'})!, /unidad/);
  assert.match(factDisplayAudit('ASTS', {...bad, unit: 'shares'})!, /unidad/);
  assert.equal(factDisplayAudit('ASTS', {...bad, unit: 'EUR/share', value: '2.8'}), null);
});
test('mobile and desktop facts both call the audit with ticker and use N/D', () => {
  // La tabla/tarjetas de hechos viven en FactsPanels; la ficha las compone.
  const panels = readFileSync('components/research/FactsPanels.tsx', 'utf8');
  const page = readFileSync('app/(root)/research/[ticker]/page.tsx', 'utf8');
  // Forma vigente: la tarjeta acepta auditProp (cruce BPA/balance inyectado);
  // sin él audita con ticker y locale como antes.
  assert.match(panels, /const audit = auditProp !== undefined \? auditProp : factDisplayAudit\(ticker, fact, locale\)/);
  assert.match(panels, /audit \? naFor\(locale\) : <><FactValueLink/);
  // La tabla de escritorio usa auditOf: cuarentena + cruce entre hechos (#9304).
  assert.match(panels, /auditOf\(fact\) \? <span className="text-gray-400">\{naFor\(locale\)\}/);
  assert.match(page, /<FactTable ticker=\{ticker\}/);
});
