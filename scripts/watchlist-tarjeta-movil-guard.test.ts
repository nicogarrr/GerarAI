import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

// Nico (3-dic-2026): en móvil cada métrica de la tarjeta de la watchlist iba
// en su propia línea (label y valor apilados) y la tarjeta ocupaba media
// pantalla. Bajo xl la fila es una rejilla de 2 columnas; la celda de la
// empresa ocupa las 2 y desde xl vuelve a ser tabla.

const src = readFileSync('app/(root)/watchlist/page.tsx', 'utf8');
const row = src.match(/<WatchlistEntry as="tr"[^>]*className="([^"]+)"/)?.[1] ?? '';
const firstCell = src.match(/<TableCell className="([^"]*)">\s*<div className="flex min-w-0 items-center gap-3">/)?.[1] ?? '';

test('la fila móvil de la watchlist es una rejilla de 2 columnas', () => {
  assert.match(row, /(^|\s)grid(\s|$)/);
  assert.match(row, /(^|\s)grid-cols-2(\s|$)/);
  assert.doesNotMatch(row, /(^|\s)block(\s|$)/);
  assert.match(row, /xl:table-row/);
  // Sin el relleno de 16px de cada celda la tarjeta móvil sigue ocupando media pantalla.
  assert.ok(row.includes('max-xl:[&>td]:p-0'), 'celdas sin relleno bajo xl');
});

test('la celda de la empresa ocupa las 2 columnas solo en móvil', () => {
  assert.match(firstCell, /(^|\s)col-span-2(\s|$)/);
  assert.match(firstCell, /xl:col-span-1/);
  assert.match(firstCell, /xl:table-cell/);
});
