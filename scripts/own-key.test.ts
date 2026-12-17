// Regresión: claves heredadas de Object como nombre de vista/acción deben caer
// al fallback, no romper el traductor (translate.ts exige cadena).
import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
// @ts-expect-error TS5097: la extensión explícita la exige node --experimental-strip-types.
import { ownKey } from '../lib/i18n/own-key.ts';

test('las claves heredadas de Object no pasan por el mapa', () => {
    const map: Record<string, string> = { price: 'data.recordKeys.price', otro: 'x.otro' };
    for (const inherited of ['toString', 'constructor', 'hasOwnProperty', '__proto__', 'valueOf']) {
        assert.equal(ownKey(map, inherited), undefined, `${inherited} debe caer al fallback`);
    }
    assert.equal(ownKey(map, 'price'), 'data.recordKeys.price');
    assert.equal(ownKey(map, 'desconocida'), undefined);
});

test('todos los indexadores de claves externas usan ownKey', () => {
    const cases: [string, RegExp][] = [
        ['components/data/RecordViews.tsx', /ownKey\(KEY_LABEL_KEYS, key\)/],
        ['app/(root)/inversores/_components/Portfolio.tsx', /ownKey\(ACTION_KEYS, row\.action\)/],
        ['components/settings/TelegramLinkPanel.tsx', /ownKey\(PUSH_TYPE_LABEL_KEYS, key\)/],
        ['components/alerts/DeliveryChannelsPanel.tsx', /ownKey\(PUSH_TYPE_LABEL_KEYS, key\)/],
        ['components/taxes/TaxesView.tsx', /ownKey\(TAX_LABEL_KEYS, key\)/],
        ['components/research/InsidersSection.tsx', /ownKey\(NATURE_KEYS, row\.nature\)/],
        ['components/research/InsidersSection.tsx', /ownKey\(NATURE_KEYS, nature\)/],
        ['components/research/InsidersSection.tsx', /ownKey\(NATURE_TONE, row\.nature\)/],
        ['components/brain/BrainExpertTeam.tsx', /ownKey\(map, token\)/],
    ];
    for (const [rel, pattern] of cases) {
        assert.match(readFileSync(rel, 'utf8'), pattern, `${rel} debe filtrar por clave propia`);
    }
    // FilingSections.tsx NO lleva ownKey a propósito: sus claves son el array
    // literal interno ['valores', 'cuentas', 'inmuebles'], nunca dato externo.
    const filings = readFileSync('components/taxes/FilingSections.tsx', 'utf8');
    assert.match(filings, /\(\['valores', 'cuentas', 'inmuebles'\] as const\)/, 'CATEGORY_LABEL_KEYS se indexa con literales internos');
});
