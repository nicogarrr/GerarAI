/**
 * Guard anti texto bruto r31 (criterio 2026-12-13): ningún etiquetador de
 * lib/labels.ts devuelve el código del backend en snake_case crudo cuando
 * llega un valor nuevo/desconocido (tier, tema macro, evento, dirección,
 * atribución, severidad, sector, instrumento, tipo de empresa), y la
 * categoría de un principio no se pinta cruda en sus 3 badges
 * (biblioteca, vista cacheada y ficha). Mismo patrón ya vigente en
 * etiquetaValor/etiquetaFactor/graphEdgeTypeLabel: humanizar, no inventar.
 *
 * Ejecutar: node --test scripts/etiquetas-sin-snake-guard.test.ts
 * (también corre dentro de npm run test:guards por descubrimiento).
 */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
// @ts-expect-error TS5097: node --experimental-strip-types necesita la extensión.
import {
  companyTypeLabel, etiquetaComponenteAtribucion, etiquetaDireccionImpacto,
  etiquetaSector, etiquetaSeveridad, etiquetaTemaMacro, etiquetaTierFuente,
  etiquetaTipoEvento, etiquetaTipoInstrumento, etiquetaValor,
} from '../lib/labels.ts';

test('código desconocido se humaniza en todos los etiquetadores, sin guiones bajos', () => {
  const casos: [string, string][] = [
    [etiquetaSector('new_sector'), 'new sector'],
    [etiquetaSector('new_sector', 'en'), 'new sector'],
    [etiquetaDireccionImpacto('very_positive'), 'very positive'],
    [etiquetaTierFuente('tier_9_future'), 'tier 9 future'],
    [etiquetaTierFuente('tier_9_future', 'en'), 'tier 9 future'],
    [etiquetaTipoEvento('new_event_type'), 'new event type'],
    [etiquetaComponenteAtribucion('new_component'), 'new component'],
    [etiquetaTipoInstrumento('new_instrument'), 'new instrument'],
    [etiquetaTipoInstrumento('new_instrument', 'en'), 'new instrument'],
    [etiquetaTemaMacro('new_macro_theme'), 'new macro theme'],
    [etiquetaSeveridad('very_high'), 'very high'],
    [companyTypeLabel('algo_que_no_existe'), 'algo que no existe'],
    [etiquetaValor('capital_allocation'), 'capital allocation'],
  ];
  for (const [got, want] of casos) {
    assert.equal(got, want);
    assert.doesNotMatch(got, /_/);
  }
  // Lo conocido no cambia.
  assert.equal(etiquetaTierFuente('tier_1_regulatory'), 'Regulatoria · T1');
  assert.equal(etiquetaSector('Technology'), 'Tecnología');
});

test('la categoría del principio no se pinta cruda en ningún badge', () => {
  for (const file of [
    'app/(root)/knowledge/page.tsx',
    'components/knowledge/KnowledgeCachedView.tsx',
    'app/(root)/research/[ticker]/page.tsx',
  ]) {
    const source = readFileSync(file, 'utf8');
    assert.doesNotMatch(source, /\{principle\.category\}<\/Badge>/, file);
    assert.match(source, /etiquetaValor\(principle\.category, locale\)/, file);
  }
});
