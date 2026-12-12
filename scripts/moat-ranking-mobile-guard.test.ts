/** Auditoría visual 2026-12-12: /screener/fosos en 390 px era una tabla de
 * 6 columnas en letra pequeña con scroll lateral, enlaces sin objetivo
 * táctil y la lista de no evaluables sin colapsar enterrando el ranking. */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const table = readFileSync('components/research/MoatRankingTable.tsx', 'utf8');
const page = readFileSync('app/(root)/screener/fosos/page.tsx', 'utf8');

test('fosos: enlaces táctiles y columna de política fuera en móvil', () => {
    assert.match(table, /min-h-11 items-center font-semibold text-teal-300/);
    assert.match(table, /hidden py-3 pl-2 md:table-cell/);
    assert.match(page, /inline-flex min-h-11 items-center text-sm text-teal-300 underline/);
});

test('no evaluables colapsadas con su recuento', () => {
    assert.match(table, /<details>[\s\S]*notEvaluableShow/);
});
