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

test('los dos indexadores de claves externas usan ownKey', () => {
    const views = readFileSync('components/data/RecordViews.tsx', 'utf8');
    assert.match(views, /ownKey\(KEY_LABEL_KEYS, key\)/, 'humanizeKey debe filtrar por clave propia');
    const portfolio = readFileSync('app/(root)/inversores/_components/Portfolio.tsx', 'utf8');
    assert.match(portfolio, /ownKey\(ACTION_KEYS, row\.action\)/, 'el mapa de acciones debe filtrar por clave propia');
});
