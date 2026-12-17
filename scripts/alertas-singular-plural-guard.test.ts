/**
 * Alertas: concordancia con 1. Salía «1 alertas silenciadas», «¿Eliminar
 * 1 alertas?», «1 disparos», «Ver las otras 1», «1 tuyas» y «1 avisos
 * archivados» porque esos textos solo tenían forma plural. Cada uno
 * elige ahora su clave One/Other (patrón de backlog.groupedOne) y el
 * resumen de reglas usa la forma con dos puntos, válida para cualquier
 * cifra. Este guard fija que las claves One existen en ES/EN con los
 * mismos placeholders y que los componentes las usan.
 * Ejecución: node --experimental-strip-types --test scripts/alertas-singular-plural-guard.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const read = (path: string) => readFileSync(new URL(`../${path}`, import.meta.url), 'utf8');
const es = JSON.parse(read('lib/i18n/messages/es/alerts.json'));
const en = JSON.parse(read('lib/i18n/messages/en/alerts.json'));

const ONE_KEYS: Array<[string, string]> = [
    ['toast', 'bulkSnoozedOne'], ['toast', 'bulkDeletedOne'],
    ['toast', 'bulkPartialSnoozedFailedOne'], ['toast', 'bulkPartialDeletedFailedOne'],
    ['confirm', 'bulkDeleteDescriptionOne'],
    ['list', 'motorEvaluatedOne'],
    ['triggered', 'showMorePageOne'],
    ['view', 'originMineOne'], ['view', 'originAutomaticOne'], ['view', 'originUnknownOne'],
    ['backlog', 'archiveConfirmOne'], ['backlog', 'archiveDoneOne'],
    ['backlog', 'pauseConfirmOne'], ['backlog', 'pauseDoneOne'], ['backlog', 'resumeDoneOne'],
];

const placeholders = (value: string) => [...value.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();

describe('alertas: singular con 1', () => {
    it('cada clave One existe en ES/EN con los mismos placeholders y dice 1', () => {
        for (const [section, key] of ONE_KEYS) {
            assert.equal(typeof es[section][key], 'string', `es ${section}.${key}`);
            assert.equal(typeof en[section][key], 'string', `en ${section}.${key}`);
            assert.deepEqual(placeholders(es[section][key]), placeholders(en[section][key]),
                `${section}.${key}`);
            assert.match(es[section][key], /\b1\b/, `es ${section}.${key}`);
        }
    });

    it('los componentes eligen la clave One cuando la cifra es 1', () => {
        const sources = [
            read('components/alerts/AlertsManager.tsx'),
            read('components/alerts/AlertsList.tsx'),
            read('components/alerts/AlertBacklogPanel.tsx'),
        ].join('\n');
        for (const [section, key] of ONE_KEYS) {
            assert.ok(sources.includes(`alerts.${section}.${key}`), `sin uso: ${section}.${key}`);
        }
    });

    it('el resumen de reglas no concuerda mal con 1', () => {
        assert.match(es.backlog.rulesSummary, /tuyas: \{mine\}/);
        assert.match(es.backlog.rulesSummaryUnknown, /sin origen: \{unknown\}/);
    });
});
