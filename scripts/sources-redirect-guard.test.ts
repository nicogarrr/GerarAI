import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

/**
 * /research/sources duplicaba «Datos y fuentes» de la ficha (documentos,
 * auditorías, subir archivo, importar URL) y se retiró como pestaña el
 * 2026-12-13. Lo único que no estaba en la ficha (pegar texto) se integró
 * en su bloque «Añadir fuente». Este guard fija que no vuelve la pestaña
 * ni la página, y que la ruta vieja redirige de forma segura.
 */

const read = (rel: string) => readFileSync(rel, 'utf8');

test('la ruta vieja solo redirige: ticker válido a la ficha, resto a Research', () => {
  const page = read('app/(root)/research/sources/page.tsx');
  assert.match(page, /redirect\(`\/research\/\$\{encodeURIComponent\(ticker\)\}\?view=fuentes#documentos`\)/);
  assert.match(page, /redirect\('\/research'\)/);
  assert.match(page, /TICKER_RE\.test\(ticker\)/);
  // «..» no es un ticker y «BRK/B» aterriza en la ficha canónica BRK.B.
  assert.match(page, /\^\[A-Z0-9\]\(\?:\[A-Z0-9\.\\-\]\{0,18\}\[A-Z0-9\]\)\?\$/);
  assert.ok(page.includes(String.raw`replace(/\//g, '.')`), 'normaliza la clase con barra antes de validar');
  assert.doesNotMatch(page, /getResearchSources|MutationForm|<table/);
});

test('no hay pestaña Fuentes en el catálogo de navegación', () => {
  const constants = read('lib/constants.ts');
  assert.doesNotMatch(constants, /href: '\/research\/sources'/);
  assert.doesNotMatch(constants, /nav\.items\.fuentes/);
});

test('pegar texto vive en la ficha y las acciones revalidan la ficha', () => {
  const ficha = read('app/(root)/research/[ticker]/page.tsx');
  assert.match(ficha, /action=\{importResearchSource\}/);
  assert.match(ficha, /id="anadir-fuente"/);
  assert.doesNotMatch(ficha, /href="\/research\/sources"/);
  const actions = read('lib/actions/research.actions.ts');
  assert.doesNotMatch(actions, /revalidatePath\('\/research\/sources'\)/);
  assert.doesNotMatch(actions, /export async function getResearchSources/);
});
