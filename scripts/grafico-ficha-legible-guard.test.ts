import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

// Gráfico de la ficha legible (auditoría UX 2026-12-16, sin i18n):
// - En escritorio los controles de rango/tipo, la lectura técnica y
//   las métricas iban a text-xs (12 px); en móvil la variable ya los
//   sube, pero en escritorio quedaban por debajo del cuerpo de la app.
//   Pasan a text-sm, mismo dato y mismas claves.
// - El grupo de rangos tenía aria-label sobre un div genérico (sin
//   rol, el lector de pantalla lo ignora); el de tipo ya tenía
//   role="group". Ahora los dos.
// - «Observado hasta» y «cierre sin confirmar» eran dos líneas
//   pequeñas seguidas: una sola línea con separador.

const src = readFileSync('components/research/CompanyTechnicalChart.tsx', 'utf8');

test('controles del gráfico a text-sm, no text-xs', () => {
  assert.doesNotMatch(src, /min-h-11 min-w-20 rounded-md px-3 text-xs/);
  assert.doesNotMatch(src, /basis-\[21%\] rounded-md px-1 text-xs/);
  assert.match(src, /basis-\[21%\] rounded-md px-1 text-sm/);
  assert.match(src, /min-h-11 min-w-20 rounded-md px-3 text-sm/);
});

test('grupo de rangos con rol, como el de tipo de gráfico', () => {
  assert.match(src, /role="group" aria-label=\{t\('research\.chart\.rangeAria'\)\}/);
  assert.match(src, /role="group" aria-label=\{t\('research\.chart\.chartType'\)\}/);
});

test('lectura técnica y métricas a text-sm y aviso de fecha en una línea', () => {
  assert.match(src, /technical-panel-\$\{snapshot\.ticker\}`\} className="mt-3 space-y-4 text-sm/);
  assert.equal(src.match(/research\.chart\.observedUntil/g)?.length, 1);
  assert.equal(src.match(/research\.chart\.unconfirmedClose/g)?.length, 1);
  assert.match(src, /observedUntil[^\n]*\} · \{t\('research\.chart\.unconfirmedClose'\)\}/);
  assert.doesNotMatch(src, /<dt className="text-xs/);
});
