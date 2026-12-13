/**
 * Duplicado cazado en r19 (sin sesión, código pantalla a pantalla):
 * Inteligencia pintaba bajo la cabecera una fila-enlace suelta a
 * /portfolio/stress, destino que ya es hijo del menú único (Estrés
 * histórico) y del catálogo. Misma fila de enlaces de riesgo que r17
 * retiró del Resumen de Cartera; el destino sigue en menú/cajón.
 * Ejecución: node --experimental-strip-types --test scripts/inteligencia-sin-enlace-estres-duplicado-guard.test.ts
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

void test('inteligencia no repite el destino Estrés del menú único', () => {
    const page = readFileSync('app/(root)/portfolio/intelligence/page.tsx', 'utf8');
    assert.doesNotMatch(page, /href="\/portfolio\/stress"/);
    assert.doesNotMatch(page, /stressLink/);
    const nav = readFileSync('lib/constants.ts', 'utf8');
    assert.match(nav, /href: '\/portfolio\/stress'/);
});
