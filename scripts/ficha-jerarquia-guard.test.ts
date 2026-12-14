/**
 * Guard: jerarquía de la ficha — lo que decide primero, el detalle después.
 *
 * Valoración: valoración → financieros → modelo → supuestos → dilución →
 * terminal (exploración). Datos y fuentes: eventos → cambios → noticias →
 * documentos → fuentes → resto → chat. Las anclas y URLs no cambian; solo
 * el orden de las secciones (y del sumario local, que lo sigue).
 *
 * Ejecutar: node --experimental-strip-types --test scripts/ficha-jerarquia-guard.test.ts
 */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const page = readFileSync('app/(root)/research/[ticker]/page.tsx', 'utf8');

function assertOrder(ids: string[]) {
  const positions = ids.map((id) => {
    const at = page.indexOf(`optionalSection('${id}'`);
    const fallback = page.indexOf(`{ id: '${id}'`);
    const pos = at >= 0 ? at : fallback;
    assert.ok(pos >= 0, `sección ${id} no encontrada`);
    return pos;
  });
  for (let i = 1; i < positions.length; i += 1) {
    assert.ok(positions[i] > positions[i - 1], `${ids[i]} debe ir después de ${ids[i - 1]}`);
  }
}

test('Valoración: modelo y supuestos antes que dilución y terminal', () => {
  assertOrder(['valoracion', 'financieros', 'modelo', 'supuestos', 'dilucion', 'terminal']);
});

test('Datos: cambios y noticias antes que el archivo de documentos', () => {
  assertOrder(['eventos', 'cambios', 'noticias', 'documentos', 'fuentes', 'superinversores', 'chat']);
});

test('Resumen: tesis primero, red flags al final', () => {
  assertOrder(['tesis-actual', 'oportunidad', 'comparables', 'foso', 'red-flags']);
});
