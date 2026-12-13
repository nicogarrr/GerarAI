/**
 * Guard de margen único (orden 2026-12-13, barrido r30): el shell de
 * app/(root)/layout.tsx ya pone el margen de página (pt-5 / md:py-6 y
 * px por breakpoint). 17 pantallas y 2 loadings añadían su propio py-*
 * encima en el <main>: el título saltaba ~24px al navegar entre ellas.
 * Ningún contenedor principal de (root) vuelve a poner py-* ni pt-* propios;
 * el pb-* de despeje inferior (barra móvil) sí puede variar por pantalla.
 *
 * Ejecutar: node --test scripts/margen-shell-unico-guard.test.mjs
 * (también corre dentro de npm run test:guards por descubrimiento).
 */
import assert from 'node:assert/strict';
import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import test from 'node:test';

function walk(dir, out = []) {
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) walk(path, out);
    else if (entry.name === 'page.tsx' || entry.name === 'loading.tsx') out.push(path);
  }
  return out;
}

test('el margen vertical lo pone solo el shell: sin py-*/pt-* en el main de (root)', () => {
  const offenders = [];
  for (const file of walk(join('app', '(root)'))) {
    const source = readFileSync(file, 'utf8');
    for (const match of source.matchAll(/<(?:main|LoadingShell)[^>]*className="([^"]*)"/g)) {
      if (/\b(?:sm:|md:|lg:)?p[yt]-\d/.test(match[1])) offenders.push(`${file}: ${match[1]}`);
    }
  }
  assert.deepEqual(offenders, [], 'doble margen vertical: quita el py-*/pt-* del contenedor, lo pone el shell');
});
