import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

// Nico (3-dic-2026): a 375px la cabecera de la ficha tenía demasiado hueco
// vertical entre logo/ticker, botones, nombre y pestañas. Medido en ASTS
// (dev, 375px): de la cabecera a las pestañas 198 -> 174 px y el precio
// empieza 48 px más arriba. Desde sm el espaciado no cambia.

const src = readFileSync('app/(root)/research/[ticker]/page.tsx', 'utf8');

test('la cabecera de la ficha usa huecos compactos en móvil y los de siempre desde sm', () => {
  const header = src.match(/<header className="([^"]+)">/)?.[1] ?? '';
  // A21: la barra de pestañas salió del header (sticky de toda la pestaña) y
  // el header quedó aún más compacto: mb-2/gap-2 en móvil, sm:mb-4/sm:gap-4.
  assert.match(header, /(^|\s)gap-2(\s|$)/);
  assert.match(header, /sm:gap-4/);
  assert.match(header, /(^|\s)mb-2(\s|$)/);
  assert.match(header, /sm:mb-4/);
});

test('la fila logo/ticker/acciones no suma hueco vertical extra en móvil', () => {
  assert.match(src, /flex flex-wrap items-start gap-x-3 gap-y-1 sm:gap-4/);
});

test('el enlace Volver móvil conserva 44px de alto con menos margen inferior', () => {
  assert.match(src, /mb-1 inline-flex min-h-\[44px\] items-center[^"]*md:hidden/);
});
