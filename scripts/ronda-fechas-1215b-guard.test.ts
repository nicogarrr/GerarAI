/**
 * Guard ronda-fechas-1215b: fechas/divisas/formato es-ES, as-of único y
 * jerga en el texto del backend (normalizeVisibleFormat) y en Hoy.
 * Ejecución: node --experimental-strip-types --test scripts/ronda-fechas-1215b-guard.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';
// @ts-expect-error TS5097: la extensión explícita la exige node --experimental-strip-types.
import { normalizeVisibleFormat } from '../lib/format.ts';

const here = dirname(fileURLToPath(import.meta.url));
const root = join(here, '..');
const source = (relativePath: string): string => readFileSync(join(root, relativePath), 'utf8');

describe('meses en inglés sin doble conversión ni días inventados', () => {
  it('la abreviatura es-ES no se reconvierte a mes largo', () => {
    // mar/may/feb/sep/jun/jul/oct/nov coinciden con la abreviatura en-US:
    // salía «15 marzo de 2026» frente a «15 dic 2026».
    assert.equal(normalizeVisibleFormat('Mar 15, 2026'), '15 mar 2026');
    assert.equal(normalizeVisibleFormat('May 15, 2026'), '15 may 2026');
    assert.equal(normalizeVisibleFormat('15 Mar 2026'), '15 mar 2026');
    assert.equal(normalizeVisibleFormat('June 15, 2026'), '15 jun 2026');
    assert.equal(normalizeVisibleFormat('December 15, 2026'), '15 dic 2026');
    // Sin día sí va el mes largo.
    assert.equal(normalizeVisibleFormat('March 2026'), 'marzo de 2026');
    assert.equal(normalizeVisibleFormat('15 mar 2026'), '15 mar 2026');
  });

  it('un día imposible se deja tal cual, como el ISO imposible', () => {
    assert.equal(normalizeVisibleFormat('Feb 31, 2026'), 'Feb 31, 2026');
    assert.equal(normalizeVisibleFormat('Apr 31, 2026'), 'Apr 31, 2026');
    assert.equal(normalizeVisibleFormat('Feb 29, 2025'), 'Feb 29, 2025');
    assert.equal(normalizeVisibleFormat('Feb 29, 2024'), '29 feb 2024');
  });

  it('a.m./p.m. a 24 h sin punto suelto', () => {
    assert.equal(normalizeVisibleFormat('9:30 a.m. ET'), '09:30 ET');
    assert.equal(normalizeVisibleFormat('2:30 p.m.'), '14:30');
    assert.equal(normalizeVisibleFormat('12:00 a.m.'), '00:00');
  });
});

describe('jerga de fecha de referencia y de periodo', () => {
  it('«as of» ante fecha es «a fecha de»', () => {
    assert.equal(normalizeVisibleFormat('as of Dec 15, 2026'), 'a fecha de 15 dic 2026');
    assert.equal(normalizeVisibleFormat('As of 2026-12-15'), 'A fecha de 15 dic 2026');
    assert.equal(normalizeVisibleFormat('as of December 2026'), 'a fecha de diciembre de 2026');
    // Sin fecha detrás no se reescribe la frase.
    assert.equal(normalizeVisibleFormat('as of now'), 'as of now');
  });

  it('Q/FY/H con año, en español; suelto no se toca', () => {
    assert.equal(normalizeVisibleFormat('Q1 2026'), '1.er trimestre de 2026');
    assert.equal(normalizeVisibleFormat('Q3 FY2026'), '3.er trimestre de 2026');
    assert.equal(normalizeVisibleFormat('H2 2026'), '2.º semestre de 2026');
    assert.equal(normalizeVisibleFormat('FY2026'), 'ejercicio 2026');
    assert.equal(normalizeVisibleFormat('Q3'), 'Q3');
    assert.equal(normalizeVisibleFormat('FY26'), 'FY26');
  });
});

describe('divisas: código delante, minúsculas y escala inglesa', () => {
  it('código delante pasa detrás con coma decimal', () => {
    assert.equal(normalizeVisibleFormat('USD 44.85'), '44,85 USD');
    assert.equal(normalizeVisibleFormat('EUR 1,234.56'), '1.234,56 EUR');
    assert.equal(normalizeVisibleFormat('usd 44.85'), '44,85 USD');
    assert.equal(normalizeVisibleFormat('44.85 usd'), '44,85 USD');
    // Un año tras el código no se agrupa a «2.026».
    assert.equal(normalizeVisibleFormat('USD 2026'), 'USD 2026');
  });

  it('escala inglesa a la escala es-ES de formatCompact', () => {
    assert.equal(normalizeVisibleFormat('$1.2B'), '1,2 mil M US$');
    assert.equal(normalizeVisibleFormat('$1.2 billion'), '1,2 mil M US$');
    assert.equal(normalizeVisibleFormat('€2.5bn'), '2,5 mil M €');
    assert.equal(normalizeVisibleFormat('1.2B USD'), '1,2 mil M USD');
    assert.equal(normalizeVisibleFormat('$3.4M'), '3,4 M US$');
    assert.equal(normalizeVisibleFormat('$1.2 trillion'), '1,2 billones US$');
  });
});

describe('Hoy: una sola sesión medida, con la última observación identificada', () => {
  it('fecha de la sesión y última hora del proveedor no se duplican ni se sustituyen entre sí', () => {
    const page = source('app/(root)/hoy/page.tsx');
    const paragraphs = [...page.matchAll(/<p\b[^>]*>([\s\S]*?)<\/p>/g)].map(([, text]) => text);
    const session = paragraphs.filter(text => text.includes("t('markets.hoy.sesion'"));
    const observation = paragraphs.filter(text => text.includes("t('markets.hoy.actualizado'"));
    assert.equal(page.match(/markets\.hoy\.sesion\b/g)?.length, 1);
    assert.equal(page.match(/markets\.hoy\.actualizado\b/g)?.length, 1);
    assert.equal(session.length, 1);
    assert.equal(observation.length, 1);
    assert.match(session[0], /fmt\.formatMarketDate\(pulso\.fechaSesion\)[\s\S]*textoBases\(pulso, t, fmt\.formatMarketDate\)/);
    assert.match(observation[0], /pulso\.actualizadoEn !== null[\s\S]*t\('markets\.hoy\.actualizado'[\s\S]*fmt\.formatUserDateTime\(pulso\.actualizadoEn \* 1000,/);
    assert.equal(page.match(/markets\.hoy\.fuente\b/g)?.length, 1);
  });
});
