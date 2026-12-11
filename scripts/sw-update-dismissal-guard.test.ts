import test from 'node:test';
import assert from 'node:assert/strict';

// @ts-expect-error TS5097: node --experimental-strip-types necesita la extensión.
import { dismissSwUpdate, dismissSwUpdateUnknown, isSwUpdateDismissed, isSwUpdateDismissalUnknownActive, swUpdateDismissalKey, SW_UPDATE_DISMISSAL_UNKNOWN_KEY, SW_UPDATE_UNKNOWN_DISMISSAL_TTL_MS } from '../lib/pwa/sw-update-dismissal.ts';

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

// Re-auditoría A10: carrera de 350 ms — si el worker no contesta a tiempo,
// `requestWaitingWorkerVersion` resuelve null y «Ahora no» no persistía
// nada, así que el aviso reaparecía en la siguiente carga. El descarte sin
// versión persiste con caducidad corta (24 h).
test('pwa: "Ahora no" sin versión del worker también persiste (carrera 350 ms)', () => {
  const storage = memoryStorage();
  assert.equal(isSwUpdateDismissalUnknownActive(storage), false);
  dismissSwUpdateUnknown(storage);
  assert.equal(isSwUpdateDismissalUnknownActive(storage), true);
  // No interfiere con el descarte por versión.
  assert.equal(isSwUpdateDismissed('2026-12-11.1', storage), false);
  // Caducidad corta: pasado el TTL vuelve a preguntar.
  const later = Date.now() + SW_UPDATE_UNKNOWN_DISMISSAL_TTL_MS + 1000;
  assert.equal(isSwUpdateDismissalUnknownActive(storage, later), false);
  // Sin storage no rompe.
  assert.equal(isSwUpdateDismissalUnknownActive(null), false);
  dismissSwUpdateUnknown(null);
});

test('pwa: un descarte sin versión corrupto no suprime el aviso', () => {
  const storage = memoryStorage();
  storage.setItem(SW_UPDATE_DISMISSAL_UNKNOWN_KEY, 'no-es-una-fecha');
  assert.equal(isSwUpdateDismissalUnknownActive(storage), false);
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
