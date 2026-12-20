import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

// Seguimiento (watchlist) por nivel y en movil, 2026-12-16:
// - La tarjeta de valoracion pintaba el resumen llano y el siguiente
//   paso en los tres niveles y el detalle experto plegado tambien en
//   Experto: el selector Simple/Intermedio/Experto no cambiaba nada
//   en esta pantalla. Ahora PlainSummary (Simple+Intermedio),
//   BeginnerNote (solo Simple) y AdvancedDetail (plegado en
//   Simple/Intermedio, abierto en Experto), con los motivos de «sin
//   valor justo» dentro del detalle tecnico, una sola vez.
// - Con la letra muy grande (125 % sobre la raiz) los objetivos
//   tactiles y las reservas anti-CLS en px fijos no escalaban con el
//   texto: pasan a rem (min-h-11, min-h-42/34/15).
// - En 360-390 px la barra de conteo/columnas/ordenar/paginacion era
//   flex-nowrap y el main recorta el desborde: lo que no cabia quedaba
//   cortado. Envuelve, y el menu de ordenar se alinea a la derecha
//   con tope de ancho de ventana.

const src = readFileSync('app/(root)/watchlist/page.tsx', 'utf8');

test('el resumen llano y el siguiente paso dependen del nivel', () => {
  assert.match(src, /<PlainSummary[^>]*>\{t\('watchlist\.page\.overview\.plainSummary'\)\}<\/PlainSummary>/);
  assert.match(src, /<BeginnerNote[^>]*>\{t\('watchlist\.page\.overview\.plainNextStep'\)\}<\/BeginnerNote>/);
  // Nada de parrafos llanos sueltos que se pinten en Experto.
  assert.doesNotMatch(src, /<p className="mt-[12] max-w-prose[^"]*">\{t\('watchlist\.page\.overview\.plain/);
});

test('el detalle experto va en AdvancedDetail con los motivos una sola vez', () => {
  assert.match(src, /<AdvancedDetail title=\{t\('watchlist\.page\.overview\.expertDetail'\)\}/);
  assert.equal(src.match(/data-testid="watchlist-unrated-reasons"/g)?.length, 1);
  const detail = src.slice(src.indexOf('<AdvancedDetail'), src.indexOf('</AdvancedDetail>'));
  assert.ok(detail.includes("t('watchlist.page.overview.expertText')"), 'texto experto dentro del detalle');
  assert.ok(detail.includes('watchlist-unrated-reasons'), 'motivos dentro del detalle');
});

test('objetivos tactiles y reservas en rem, sin px fijos que no escalen', () => {
  assert.doesNotMatch(src, /min-h-\[(44|60|136|168)px\]/);
  assert.ok((src.match(/min-h-11/g) ?? []).length >= 17, 'objetivos de 44 px al 100 % en rem');
  assert.equal(src.match(/min-h-42 sm:min-h-34/g)?.length, 3, 'reserva de la tarjeta y su fallback');
  assert.match(src, /@min-\[344px\]:min-h-15/);
});

test('la barra de paginacion envuelve y el menu de ordenar no se sale', () => {
  assert.doesNotMatch(src, /pagesNav'\)\} className="flex flex-nowrap/);
  // La primera barra gano `relative` (ancla del desplegable de ordenar
  // en movil, #10710): ambas barras envuelven, con o sin relative.
  assert.equal(src.match(/pagesNav'\)\} className="(?:relative )?flex flex-wrap/g)?.length, 2);
  assert.match(src, /absolute right-0 z-10 mt-1 min-w-44 max-w-\[calc\(100vw-2rem\)\]/);
});
