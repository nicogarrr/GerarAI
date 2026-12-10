/**
 * Guarda de claves i18n de la PWA: toda clave ui.pwa.* / alerts.push.* usada
 * en los componentes (InstallApp, InstallPromptBanner, ServiceWorkerRegister,
 * PushNotifications) existe con texto no vacío en es Y en. Una clave que falta
 * se pinta en crudo al usuario ("ui.pwa.installButton") y no rompe ningún test
 * de componente, que mockea useT como identidad.
 *
 * Ejecución: node --experimental-strip-types --test scripts/pwa-i18n-keys-guard.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const SOURCES = [
    'components/pwa/InstallApp.tsx',
    'components/pwa/InstallPromptBanner.tsx',
    'components/pwa/ServiceWorkerRegister.tsx',
    'components/alerts/PushNotifications.tsx',
];

function lookup(bundle: unknown, dotted: string): unknown {
    return dotted.split('.').reduce<unknown>((node, key) => {
        if (node && typeof node === 'object') return (node as Record<string, unknown>)[key];
        return undefined;
    }, bundle);
}

function keysIn(source: string, prefix: string): string[] {
    const re = new RegExp(`\\b(?:t|ti)\\('(${prefix}[^']+)'\\)`, 'g');
    return [...new Set([...source.matchAll(re)].map((m) => m[1]))];
}

describe('guarda i18n de la PWA', () => {
    for (const [prefix, ns] of [['ui.pwa.', 'ui'], ['alerts.push.', 'alerts']] as const) {
        const es = JSON.parse(readFileSync(`lib/i18n/messages/es/${ns}.json`, 'utf8'));
        const en = JSON.parse(readFileSync(`lib/i18n/messages/en/${ns}.json`, 'utf8'));
        const used = SOURCES.flatMap((file) => keysIn(readFileSync(file, 'utf8'), prefix));
        it(`${prefix}*: ${used.length} claves usadas, todas con texto en es y en`, () => {
            assert.ok(used.length > 0, 'la guarda no encontró claves: patrón roto');
            for (const key of used) {
                for (const [lang, bundle] of [['es', es], ['en', en]] as const) {
                    const value = lookup(bundle, key.split('.').slice(1).join('.'));
                    assert.ok(typeof value === 'string' && value.trim().length > 0,
                        `falta ${key} en ${lang} (${ns}.json)`);
                }
            }
        });
    }
});
