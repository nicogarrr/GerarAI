/**
 * Techo de espera de las lecturas de Ajustes (lib/settings/with-timeout).
 * Ejecucion: node --experimental-strip-types --test scripts/settings-timeout.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
// @ts-expect-error TS5097: node --experimental-strip-types necesita la extensión
// (quitarla rompe la ejecución con ERR_MODULE_NOT_FOUND; mismo patrón que lib/i18n/t.ts).
import { SETTINGS_READ_TIMEOUT_MS, withSettingsTimeout } from '../lib/settings/with-timeout.ts';

function deferred<T>() {
  let resolve!: (value: T | PromiseLike<T>) => void;
  const promise = new Promise<T>((r) => { resolve = r; });
  return { promise, resolve };
}

describe('withSettingsTimeout', () => {
  it('el techo por defecto es 10 s', () => {
    assert.equal(SETTINGS_READ_TIMEOUT_MS, 10_000);
  });
  it('devuelve el valor cuando la lectura llega a tiempo', async () => {
    assert.equal(await withSettingsTimeout(Promise.resolve('ok'), 50), 'ok');
  });
  it('devuelve null cuando la lectura supera el techo', async () => {
    const { promise } = deferred<string>();
    assert.equal(await withSettingsTimeout(promise, 10), null);
  });
  it('devuelve null cuando la lectura falla y el llamador ya la capturó', async () => {
    const failed = Promise.reject(new Error('caído')).catch(() => null);
    assert.equal(await withSettingsTimeout(failed, 50), null);
  });
});
