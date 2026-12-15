/**
 * Guard anti-regresión: códigos internos visibles al usuario.
 *
 * Auditoría ficha/cartera 2026-12-14: salían en pantalla el método del
 * foso en crudo («MOAT_EVIDENCE_V2», dos veces), la fuente de posición
 * «ibkr_flex» y motivos «valoracion_en_suspenso» en Patrimonio, claves de
 * métrica («net_income») y source_type en Red flags, la confianza de la
 * evidencia como Decimal crudo («0.8000»), un placeholder que pedía teclear
 * «sec_filing / investor_relations» y fuentes sin etiquetar en eventos,
 * capital, precios y analistas. Todo código del backend pasa por
 * sourceDisplay / etiquetaValor / metricLabel (que humanizan lo desconocido)
 * y las cifras por el formateador del locale.
 *
 * Ejecutar: node --experimental-strip-types --test scripts/codigos-internos-guard.test.ts
 */
import assert from 'node:assert/strict';
import { readdirSync, readFileSync } from 'node:fs';
import path from 'node:path';
import test from 'node:test';
// @ts-expect-error TS5097: node --experimental-strip-types necesita la extensión.
import { SOURCE_KEY_LABELS } from '../lib/research/source-label-keys.ts';

function tsxFiles(dir: string): string[] {
  const out: string[] = [];
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) out.push(...tsxFiles(full));
    else if (entry.name.endsWith('.tsx')) out.push(full);
  }
  return out;
}

const SURFACES = [...tsxFiles('app'), ...tsxFiles('components')].filter(
  (file) => !file.includes('liquid-glass'),
);

test('ningún placeholder pide teclear un código interno (salvo el identificador que define el usuario en el screener)', () => {
  const offenders: string[] = [];
  for (const file of SURFACES) {
    if (file.endsWith(path.join('screeners', 'FilterFields.tsx'))) continue;
    const src = readFileSync(file, 'utf8');
    for (const match of src.matchAll(/placeholder="[^"]*\b[a-z]+_[a-z_]+\b[^"]*"/g)) {
      offenders.push(`${file}: ${match[0]}`);
    }
  }
  assert.deepEqual(offenders, []);
});

test('ninguna superficie pinta el method del agregado ni .confidence en crudo (flow.method es prosa localizada)', () => {
  const offenders: string[] = [];
  for (const file of SURFACES) {
    const src = readFileSync(file, 'utf8');
    for (const match of src.matchAll(/\{\s*(?:[A-Za-z_$][\w$.?]*\.confidence|(?:aggregate|moat|score)\.method)\s*\}/g)) {
      // Excepción documentada: `ct` es el diccionario i18n — `{ct.confidence}`
      // pinta la ETIQUETA traducida («Confianza»), no el código crudo.
      if (match[0] === '{ct.confidence}') continue;
      offenders.push(`${file}: ${match[0]}`);
    }
  }
  assert.deepEqual(offenders, []);
});

test('las fuentes de posición y documento conocidas tienen etiqueta (ibkr_flex y compañía)', () => {
  for (const id of ['ibkr_flex', 'market_refresh', 'sec_filing', 'investor_relations', 'earnings_call', 'manual']) {
    assert.ok(Object.hasOwn(SOURCE_KEY_LABELS, id), `falta etiqueta para ${id}`);
  }
  const es = JSON.parse(readFileSync('lib/i18n/messages/es/researchShared.json', 'utf8'));
  const en = JSON.parse(readFileSync('lib/i18n/messages/en/researchShared.json', 'utf8'));
  for (const key of ['ibkrFlex', 'marketRefresh', 'secFiling', 'investorRelations', 'earningsCall']) {
    assert.equal(typeof es.sourceLabels.source[key], 'string', `es ${key}`);
    assert.equal(typeof en.sourceLabels.source[key], 'string', `en ${key}`);
    assert.doesNotMatch(es.sourceLabels.source[key], /[a-z]+_[a-z]+/, `es ${key} en crudo`);
  }
});

test('Patrimonio, foso y red flags etiquetan fuente/motivo/métrica en vez de pintarlos crudos', () => {
  const wealth = readFileSync('components/portfolio/PortfolioWealth.tsx', 'utf8');
  assert.doesNotMatch(wealth, /\$\{b\.source\}|\$\{e\.source\}|\$\{e\.reason\}|\$\{c\.source\}/);
  assert.match(wealth, /sourceDisplay\(b\.source, ti\)/);
  assert.match(wealth, /excludedReasonHold/);

  const moat = readFileSync('components/research/MoatPanel.tsx', 'utf8');
  assert.doesNotMatch(moat, /\{aggregate\.method\}/);
  assert.doesNotMatch(moat, /version: moat\.score_version/);

  const redFlags = readFileSync('components/research/RedFlagsPanel.tsx', 'utf8');
  assert.doesNotMatch(redFlags, /missing_inputs\.join/);
  assert.match(redFlags, /metricLabel\(metric, locale\)/);
  assert.match(redFlags, /sourceDisplay\(input\.source, t\)/);
});

test('la confianza de la evidencia se pinta como porcentaje del locale', () => {
  const src = readFileSync('components/research/ClaimEvidenceList.tsx', 'utf8');
  assert.match(src, /formatPercent\(item\.confidence/);
});
