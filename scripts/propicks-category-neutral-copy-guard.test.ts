/**
 * Guard del copy MEDIDO de las categorías del embudo (components/proPicks/
 * category-display.ts) y de su uso en la caja «Sobre ProPicks IA».
 *
 * Antes la caja afirmaba en literal «Valoración y momentum: neutras en los picks
 * actuales sin datos», una afirmación fija sobre un run concreto: el día que el
 * embudo trajera CFROI/WACC o momentum, el copy seguiría mintiendo, y un
 * «faltan» insinúa una cobertura que nadie va a completar. Ahora la frase se
 * deriva de los picks.
 *
 * Ejecutar: node --experimental-strip-types --test scripts/propicks-category-neutral-copy-guard.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

// @ts-expect-error TS5097: la extensión explícita la exige node --experimental-strip-types.
import { CATEGORY_KEYS, categoryNeutralNote, CATEGORY_CAUSE_KEYS } from '../components/proPicks/category-display.ts';
// @ts-expect-error TS5097: idem.
import { SCORE_NEUTRAL_FACT_FLAGS, MIN_SCORE_COVERAGE_RATIO } from '../lib/utils/propicksValidation.ts';

import type { TranslateFn } from '../lib/i18n/translate';

const dict = JSON.parse(readFileSync('lib/i18n/messages/es/propicks.json', 'utf8'));
const t: TranslateFn = (key, vars) => {
  const value = key.split('.').slice(1).reduce((node: unknown, part) => (node as Record<string, unknown>)?.[part], dict) as string;
  return value.replace(/\{(\w+)\}/g, (_, token: string) => String(vars?.[token] ?? ''));
};

const cards = readFileSync('components/proPicks/EnhancedProPicksContent.tsx', 'utf8');

describe('copy de cobertura de la selección visible', () => {
  it('sin picks no se afirma nada', () => {
    assert.equal(categoryNeutralNote({}, 0, t), null);
  });

  it('solo con cobertura completa se afirman las seis categorías', () => {
    const note = categoryNeutralNote({}, 12, t);
    assert.ok(note);
    assert.equal(note.marker, '✓');
    assert.deepEqual(note.missingKeys, []);
    assert.match(note.text, /Cobertura completa: las 6 categorías/);
  });

  it('cuenta faltantes por categoría y distingue entradas ausentes de un 50 medido', () => {
    const note = categoryNeutralNote({ value: 4, momentum: 20 }, 20, t);
    assert.ok(note);
    assert.equal(note.marker, '~');
    assert.deepEqual(note.missingKeys, ['value', 'momentum']);
    assert.match(note.text, /Rentabilidad sobre coste del capital: 4 de 20 sin datos/);
    assert.match(note.text, /Momentum: 20 de 20 sin datos/);
    assert.match(note.text, /quedan fuera del score general: los pesos se renormalizan/);
    assert.match(note.text, /no entran como 50 neutro/);
  });

  it('las seis causas son las métricas que el embudo lee de verdad', () => {
    assert.equal(CATEGORY_KEYS.length, 6);
    for (const key of CATEGORY_KEYS) {
      assert.ok(t(CATEGORY_CAUSE_KEYS[key]).length > 0, `${key} sin causa declarada`);
    }
    assert.match(categoryNeutralNote({ debtLiquidity: 5 }, 5, t)?.text ?? '', /no aplica a bancos/);
  });

  it('los flags sin-datos del score coinciden con los de la tarjeta y el mínimo es 60 %', () => {
    // Criterio único: la categoría que la tarjeta pinta n/d es exactamente
    // la que queda fuera del score renormalizado.
    const display = readFileSync('lib/propicks/category-display.ts', 'utf8');
    for (const flags of Object.values(SCORE_NEUTRAL_FACT_FLAGS)) {
      for (const flag of flags) assert.ok(display.includes(flag), `${flag} no está en category-display`);
    }
    assert.equal(MIN_SCORE_COVERAGE_RATIO, 0.6);
    const funnel = readFileSync('data-engine/app/services/propicks_funnel_service.py', 'utf8');
    assert.match(funnel, /MIN_SCORE_COVERAGE_RATIO = 0\.6/);
  });

  it('la línea medida deriva la cobertura de los marcadores de las tarjetas', () => {
    assert.match(cards, /picks\.filter\(\(pick\) => categoryDisplay\(pick, key\)\.kind === 'neutral'\)\.length/);
    assert.match(cards, /categoryNeutralNote\(missingByCategory, picks\.length, t\)/);
    assert.match(cards, /\{neutralNote\.marker\} \{neutralNote\.text\}/);
  });
});
