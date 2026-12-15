/**
 * Guarda del aviso único de canales (r62): sin canal externo activable
 * sin el usuario, la bandeja in-app es el canal y el aviso va UNA vez
 * con motivo exacto + paso de vinculación existente. Repetir el enlace
 * en cada tarjeta disparada era el duplicado que esta guarda caza.
 * Ejecución: node --experimental-strip-types --test scripts/alerts-channel-notice-guard.test.ts
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';

const here = dirname(fileURLToPath(import.meta.url));
const source = (rel: string) => readFileSync(join(here, '..', rel), 'utf8');

void test('el aviso de canales se define una vez y las tarjetas no repiten el enlace', () => {
    const manager = source('components/alerts/AlertsManager.tsx');
    assert.ok(!manager.includes('alerts.triggered.noChannels'),
        'cada fila sin canales repetía «sin canales» enlazando al panel');
    assert.match(manager, /inactiveReasons\.map\(\(entry\) =>/);
    assert.match(manager, /entry\.step\.href/);
    // Canal por tarjeta solo si la entrega falló (con motivo visible): el
    // estado general ya va una vez arriba; repetir «En la app» por fila era
    // la fila de ruido que la ronda r61 quita.
    assert.match(manager, /item\.deliveries\[channel\]\?\.status === 'failed'/);
    assert.doesNotMatch(manager, /item\.channels\.length === 0/);
});

void test('los pasos solo apuntan a vinculación/panel ya existentes', () => {
    const status = source('lib/alerts/channel-status.ts');
    const hrefs = [...status.matchAll(/href: '([^']+)'/g)].map((match) => match[1]);
    assert.ok(hrefs.length > 0);
    for (const href of hrefs) {
        assert.ok(href === '/settings/conexiones' || href === '#canales-entrega', href);
    }
    const summary = source('components/alerts/AlertChannelSummary.tsx');
    assert.ok(!summary.includes('/settings#telegram'),
        'la vinculación vive en /settings/conexiones, como en el panel');
});

void test('badge y lista prioritaria cuentan lo mismo: crítica+alta abiertas', () => {
    const badge = source('lib/alerts/badge.ts');
    const inbox = source('lib/alerts/inbox.ts');
    assert.match(badge, /return count\.critical \+ count\.high;/);
    assert.match(inbox, /page\.priorityOnly \? actionableCount\(page\.openCount\) : page\.total/);
});

void test('la línea que reconcilia badge y lista es corta y con las dos cifras', () => {
    const es = JSON.parse(source('lib/i18n/messages/es/alerts.json'));
    const line = es.triggered.globalSummary;
    // Forma vigente: «Por revisar {pending} ({summary})» — las dos cifras.
    assert.match(line, /\{pending\}/);
    assert.match(line, /\{summary\}/);
    assert.match(line, /[Pp]or revisar/);
    assert.ok(line.length < 80, `globalSummary volvió a ser un párrafo: ${line}`);
});
