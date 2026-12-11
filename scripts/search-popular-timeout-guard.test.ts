/**
 * Búsqueda universal atascada en «Cargando acciones…» (auditoría 6, hallazgo 3):
 * el fetch de populares no tenía tope y UN solo flag `loading` tapaba TODOS
 * los resultados (incluidas las secciones navegables locales, que no dependen
 * del proveedor) mientras cargaban las populares. Ahora el fetch tiene tope
 * de 10 s (TIMEOUTS.API_REQUEST) y la carga de populares es un estado aparte:
 * los resultados previos y las secciones locales siguen visibles mientras
 * carga, y el error del proveedor es un aviso encima, no un sustituto de todo.
 *
 * Ejecucion: node --experimental-strip-types --test scripts/search-popular-timeout-guard.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const fetchPopular = readFileSync('lib/search/popular-stocks-fetch.ts', 'utf8');
const dialog = readFileSync('components/SearchCommandDialog.tsx', 'utf8');

describe('search popular timeout guard', () => {
  it('el fetch de populares tiene tope (no cuelga el buscador)', () => {
    assert.match(fetchPopular, /AbortSignal\.timeout\(TIMEOUTS\.API_REQUEST\)/);
  });

  it('la carga de populares es un estado aparte de la búsqueda', () => {
    assert.match(dialog, /const \[popularLoading, setPopularLoading\] = useState\(false\)/);
    assert.match(dialog, /setPopularLoading\(true\)/);
    assert.match(dialog, /setPopularLoading\(false\)/);
  });

  // La visibilidad durante la carga, los fallos concurrentes y la ausencia
  // de acciones duplicadas se prueban con el diálogo montado en Vitest.
});
