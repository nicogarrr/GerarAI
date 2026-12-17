import assert from 'node:assert/strict';
import test from 'node:test';
// @ts-expect-error Node strip-types requires the explicit TS extension.
import { perState } from '../lib/research/per.ts';

const base = { ticker: 'KO', providerAvailable: true };

test('PER solo con dato positivo y verificable del listado US', () => {
  assert.equal(perState({ ...base, quoteSymbol: 'KO', peTTM: 26.4 }).value, 26.4);
});

test('sin dato verificable el PER es null con motivo, nunca 0 ni inventado', () => {
  for (const peTTM of [undefined, null, 0, -3, Number.NaN, '26']) {
    const state = perState({ ...base, quoteSymbol: 'KO', peTTM });
    assert.equal(state.value, null);
    assert.ok(state.note);
  }
});

test('un listado no-US o sin mapear no usa el PER del ADR/homónimo', () => {
  assert.equal(perState({ ticker: 'ASML', quoteSymbol: 'ASML.AS', peTTM: 40, providerAvailable: true }).value, null);
  assert.equal(perState({ ticker: 'ASML', quoteSymbol: null, peTTM: 40, providerAvailable: true }).value, null);
});

test('la ficha enseña el PER con su motivo', async () => {
  const { readFileSync } = await import('node:fs');
  const page = readFileSync('app/(root)/research/[ticker]/page.tsx', 'utf8');
  // PER canonico unico (precio vivo / BPA TTM): ya no el peTTM del proveedor.
  // A19 (#8160): tercer argumento = base ADR de keyStats (sin el, el PER de
  // un ADR salia inflado x ratio, p. ej. BABA x8); el pin exige esa base.
  assert.match(page, /canonicalPer\(\{ price: quote\.price, currency: quote\.currency \}, eps, adrBasis\(keyStats\)\)/);
  assert.doesNotMatch(page, /getCompanyPer\(/);
  const row = readFileSync('components/research/LiveCanonicalPer.tsx', 'utf8');
  const per = page.match(/<LiveCanonicalPer\b[\s\S]*?>/)?.[0] ?? '';
  assert.match(per, /initialValue=\{per\.value\}/);
  assert.match(per, /initialNote=\{per\.note\}/);
  assert.match(row, /t\('research\.fichaPerTtm'\)/);
  assert.match(row, /const note = recovered \? recovered\.note : initialNote;/);
  assert.match(row, /\{note \? <p[^>]*>\{note\}<\/p> : null\}/);
  assert.match(page, /research\.fichaPerUnavailable/);
});
