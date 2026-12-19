/**
 * Guard: cabecera de la ficha en móvil. A 375px la fila [logo + ticker +
 * acciones] dejaba ~66px para el h1 (los 3 botones son shrink-0, ~200px) y
 * `truncate` elidía hasta tickers de 4 letras — medido en prod (2 dic 2026):
 * UBER «UB…» (66<73px), ASTS (66<70), BFIT.AS (66<101).
 * Contrato: la fila permite wrap y las acciones bajan a una fila propia a
 * todo el ancho en <sm, alineadas a la derecha; el h1 conserva `truncate`
 * como guarda para tickers absurdamente largos; en ≥sm no cambia nada.
 * La medición geométrica real vive en e2e/ficha-header-mobile.spec.ts.
 * Ejecución: node --experimental-strip-types --test scripts/ficha-header-mobile-guard.test.ts
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const SOURCE = readFileSync(
    new URL('../app/(root)/research/[ticker]/page.tsx', import.meta.url),
    'utf8',
);

// Bloque de la cabecera: de la fila del logo al nav de la ficha.
const headerStart = SOURCE.indexOf('<header className=');
const headerEnd = SOURCE.indexOf('<CompanyNavigation', headerStart);
assert.ok(headerStart > -1 && headerEnd > headerStart, 'cabecera de ficha localizable');
const header = SOURCE.slice(headerStart, headerEnd);

void test('la fila logo+ticker+acciones permite wrap', () => {
    assert.match(header, /flex flex-wrap items-start gap-x-3 gap-y-1 sm:gap-4/);
});

void test('las acciones bajan a fila propia a todo el ancho solo en <sm', () => {
    const actions = header.slice(header.indexOf('<FollowButton') - 200, header.indexOf('<FollowButton'));
    assert.match(actions, /max-sm:basis-full/);
    assert.match(actions, /max-sm:justify-end/);
    assert.match(actions, /max-sm:min-w-0/);
    assert.match(actions, /max-sm:flex-wrap/);
    assert.doesNotMatch(actions, /\s-mr-2\b/);
    // Sin basis-full a partir de sm: los botones vuelven a la línea del ticker.
    assert.doesNotMatch(actions, /(?<!max-)sm:basis-full/);
});

void test('el h1 del ticker conserva truncate como guarda', () => {
    const h1 = header.slice(header.indexOf('<h1'), header.indexOf('</h1>'));
    assert.match(h1, /min-w-0 truncate /);
});

void test('el menú de acciones acota el alto al espacio real sin perder el scroll interno', () => {
    const menu = readFileSync(new URL('../components/research/CompanyActionsMenu.tsx', import.meta.url), 'utf8');
    assert.match(menu, /max-h-\[min\(75dvh,34rem,var\(--radix-popover-content-available-height\)\)\]/);
    assert.match(menu, /overflow-y-auto overscroll-contain/);
});
