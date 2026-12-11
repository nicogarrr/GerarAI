import test from 'node:test';
import assert from 'node:assert/strict';

// @ts-expect-error TS5097: node --experimental-strip-types necesita la extensión.
import { dismissSwUpdate, isSwUpdateDismissed, swUpdateDismissalKey } from '../lib/pwa/sw-update-dismissal.ts';

function memoryStorage() {
  const map = new Map<string, string>();
  return {
    getItem: (key: string) => (map.has(key) ? map.get(key)! : null),
    setItem: (key: string, value: string) => { map.set(key, value); },
  };
}

// Auditorías 9/10/11: «Ahora no» no persistía nada y el aviso reaparecía
// en cada carga. El descarte es por versión del SW.
test('pwa: descartar una versión no descarta la siguiente', () => {
  const storage = memoryStorage();
  assert.equal(isSwUpdateDismissed('2026-12-10.1', storage), false);
  dismissSwUpdate('2026-12-10.1', storage);
  assert.equal(isSwUpdateDismissed('2026-12-10.1', storage), true);
  assert.equal(isSwUpdateDismissed('2026-12-11.2', storage), false);
  assert.equal(
    swUpdateDismissalKey('2026-12-10.1'),
    'gerarai:sw-update-dismissed:2026-12-10.1',
  );
});

test('pwa: sin storage no rompe (entorno sin localStorage)', () => {
  assert.equal(isSwUpdateDismissed('2026-12-10.1', null), false);
  dismissSwUpdate('2026-12-10.1', null);
});

// Listón 0.7: el aviso no debe tapar el buscador. El Toaster global sigue en
// top-center; solo el aviso de actualización del SW lleva posición propia
// abajo. Es el único toast de este fichero.
test('pwa: el aviso de actualización no usa top-center (no tapa el buscador)', async () => {
  const { readFile } = await import('node:fs/promises');
  const source = await readFile(
    new URL('../components/pwa/ServiceWorkerRegister.tsx', import.meta.url),
    'utf8',
  );
  const call = source.slice(source.indexOf('toast.message('));
  assert.ok(call.includes("position: 'bottom-center'"), 'el toast del SW debe llevar position bottom-center');
});
