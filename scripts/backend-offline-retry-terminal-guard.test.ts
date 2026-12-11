/**
 * Reintento tras caída atascado en «intento 4 de 4»:
 * al agotar los 4 reintentos automáticos el texto desaparecía sin estado
 * final y el botón «Reintentar» manual era un `<Link>` a la MISMA URL, un
 * no-op del App Router que no hacía nada visible.
 *
 * Rebase a main 6a4559e6: main ya trae el estado terminal del reintento
 * automático (BackendOfflineAutoRetry con estado persistido en sessionStorage
 * y clave ui.system.autoRetryDone), así que esta PR conserva solo la parte
 * que faltaba: el reintento manual como ancla nativa (carga completa).
 * La recarga NO reinicia el ciclo automático: su estado persiste en
 * sessionStorage y un ciclo agotado sigue agotado hasta expirar su
 * ventana. El test comprueba el ancla nueva y
 * el estado terminal que ya trae main, para que una regresión no lo pierda.
 *
 * Ejecucion: node --experimental-strip-types --test scripts/backend-offline-retry-terminal-guard.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const offline = readFileSync('components/system/BackendOffline.tsx', 'utf8');
const retry = readFileSync('components/system/BackendOfflineAutoRetry.tsx', 'utf8');

describe('backend offline retry terminal guard', () => {
  it('el reintento manual es una carga completa, no un Link a la misma URL', () => {
    assert.ok(!offline.includes("import Link from 'next/link'"), 'sin next/link en BackendOffline');
    assert.match(offline, /<a href=\{retryHref\}>/);
  });

  it('al agotar los reintentos hay estado terminal, no null ni contador', () => {
    assert.ok(!retry.includes('return null'), 'sin return null al agotar');
    assert.ok(!retry.includes("ui.system.autoRetry', { attempt"), 'sin contador «intento X de 4»');
    assert.match(retry, /ui\.system\.autoRetryDone/);
    assert.match(retry, /isBackendRetryExhausted/);
  });

  it('la clave de estado terminal existe en español e inglés', () => {
    const es = JSON.parse(readFileSync('lib/i18n/messages/es/ui.json', 'utf8'));
    const en = JSON.parse(readFileSync('lib/i18n/messages/en/ui.json', 'utf8'));
    assert.equal(typeof es.system.autoRetryDone, 'string');
    assert.equal(typeof en.system.autoRetryDone, 'string');
  });
});
