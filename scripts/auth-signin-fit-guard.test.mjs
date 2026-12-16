/**
 * Sign-in (captura de Nicolas, 2026-12-16): el panel derecho se cortaba en
 * portatil bajo y no habia scroll (ni debia): py-16 + cita text-2xl con
 * mb-16 + tarjeta alta superaban 100dvh y lg:overflow-hidden lo tapaba.
 * El panel debe caber entero: ritmo vertical compacto y bloque centrado.
 */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const read = (p) => readFileSync(p, 'utf8');

test('panel derecho de auth: cabe en 100dvh sin scroll en portatil bajo', () => {
  const css = read('app/globals.css');
  const right = css.slice(css.indexOf('.auth-right-section'), css.indexOf('.auth-blockquote'));
  assert.doesNotMatch(right, /lg:py-16/, 'py-16 empujaba el panel fuera de pantalla');
  assert.match(right, /lg:py-8/);
  assert.match(right, /justify-center/);
  const quote = css.slice(css.indexOf('.auth-blockquote'), css.indexOf('.form-title'));
  assert.doesNotMatch(quote, /lg:mb-8/);
  assert.match(quote, /leading-snug/);
});

test('layout auth: sin hueco mb-16 tras la cita y tarjeta compacta', () => {
  const layout = read('app/(auth)/layout.tsx');
  assert.doesNotMatch(layout, /lg:mb-16/);
  assert.match(layout, /lg:mb-6/);
  assert.doesNotMatch(layout, /bg-surface-overlay p-6/);
  assert.match(layout, /bg-surface-overlay p-5/);
});
