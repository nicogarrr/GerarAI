/**
 * i18n ux-r18: dos fugas cazadas sin sesión.
 * 1) La flecha de vuelta de /research/news pintaba el literal 'Research'
 *    en cualquier idioma; la etiqueta del destino ya existe (nav.research,
 *    la misma del menú lateral).
 * 2) gemReasonValue recibía locale pero la rama deuda neta/EBITDA formateaba
 *    siempre es-ES: en inglés salía «1,5x» junto a cifras con punto decimal.
 * Ejecución: node --experimental-strip-types --test scripts/i18n-sin-literales-ux-r18-guard.test.ts
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

void test('noticias: la vuelta usa la etiqueta i18n del destino, sin literal', () => {
    const page = readFileSync('app/(root)/research/news/page.tsx', 'utf8');
    assert.doesNotMatch(page, /: 'Research'\}/);
    assert.match(page, /t\('nav\.research'\)/);
});

void test('gems: ningún formato numérico ignora el locale recibido', () => {
    const src = readFileSync('components/proPicks/gemsFormat.ts', 'utf8');
    assert.doesNotMatch(src, /NumberFormat\('es-ES'/);
    assert.match(src, /const tag = locale === 'en' \? 'en-US' : 'es-ES'/);
});
