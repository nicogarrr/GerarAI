// @ts-expect-error TS5097: node --experimental-strip-types necesita la extensión.
import { FICHA_STATUS_KEYS } from '../lib/research/ficha-enum-keys.ts';
// @ts-expect-error TS5097: node --experimental-strip-types necesita la extensión.
import { RATING_KEYS } from '../lib/research/rating-keys.ts';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const ficha = readFileSync('app/(root)/research/[ticker]/page.tsx', 'utf8');
const indice = readFileSync('app/(root)/research/page.tsx', 'utf8');
const memo = readFileSync('components/research/ThesisMemo.tsx', 'utf8');

// Vocabulario completo de thesis_service._rating: la UI no puede enseñar
// ninguno en crudo (F338: el historial mostraba "expensive" en inglés).
const MOTOR_RATINGS = ['attractive', 'expensive', 'incomplete_price', 'watch', 'blocked', 'insufficient_data'];

test('F338: la ficha cubre todos los ratings del motor de tesis en español', () => {
    // La ficha etiqueta via i18n: enum -> clave (FICHA_STATUS_KEYS/RATING_KEYS)
    // -> texto en research.json. Se resuelve la clave completa, no el fuente.
    const es = JSON.parse(readFileSync('lib/i18n/messages/es/research.json', 'utf8'));
    const esShared = JSON.parse(readFileSync('lib/i18n/messages/es/researchShared.json', 'utf8'));
    const resolve = (key: string): string | undefined => {
        const root = key.startsWith('researchShared.') ? esShared : es;
        const parts = key.replace(/^researchShared\./, '').replace(/^research\./, '').split('.');
        return parts.reduce((acc: unknown, part) => (acc as Record<string, unknown>)?.[part], root) as string | undefined;
    };
    for (const rating of MOTOR_RATINGS) {
        const key = FICHA_STATUS_KEYS[rating] ?? RATING_KEYS[rating];
        assert.ok(key, `ficha sin ${rating}`);
        assert.ok(resolve(key), `clave ${key} sin texto en español`);
    }
    assert.match(ficha, /Object\.hasOwn\(FICHA_STATUS_KEYS, value\)[\s\S]{0,120}Object\.hasOwn\(RATING_KEYS, value\)/, 'label() debe consultar ambos mapas');
});

test('F338: el indice cubre todos los ratings del motor de tesis en español', () => {
    for (const rating of MOTOR_RATINGS) {
        assert.match(indice, new RegExp(`${rating}: '[^']+'`), `indice sin ${rating}`);
    }
});

test('F338: el memo etiqueta rating y status en vez de mostrarlos en crudo', () => {
    // El memo etiqueta via i18n: enum -> clave (RATING_KEYS/STATUS_KEYS) ->
    // texto en research.json. Las tablas ES duplicadas se retiraron al quedar
    // cubiertas al 100% por los mapas de claves.
    const es = JSON.parse(readFileSync('lib/i18n/messages/es/research.json', 'utf8'));
    const esShared = JSON.parse(readFileSync('lib/i18n/messages/es/researchShared.json', 'utf8'));
    const resolve = (key: string): string | undefined => {
        const root = key.startsWith('researchShared.') ? esShared : es;
        const parts = key.replace(/^researchShared\./, '').replace(/^research\./, '').split('.');
        return parts.reduce((acc: unknown, part) => (acc as Record<string, unknown>)?.[part], root) as string | undefined;
    };
    assert.match(memo, /keyedLabel\(t, RATING_KEYS, thesis\.rating\)/, 'memo debe etiquetar rating via RATING_KEYS');
    assert.match(memo, /keyedLabel\(t, STATUS_KEYS, thesis\.status\)/, 'memo debe etiquetar status via STATUS_KEYS');
    for (const rating of MOTOR_RATINGS) {
        const key = RATING_KEYS[rating] ?? FICHA_STATUS_KEYS[rating];
        assert.ok(key, `memo sin clave para ${rating}`);
        assert.ok(resolve(key), `clave ${key} sin texto en español`);
    }
    assert.doesNotMatch(memo, /` ?\$\{thesis\.rating\}`/, 'memo no debe renderizar thesis.rating en crudo');
    assert.doesNotMatch(memo, /` ?\$\{thesis\.status\}`/, 'memo no debe renderizar thesis.status en crudo');
});

test('F343: el memo etiqueta las franjas horarias de catalizadores y nunca las muestra en crudo', () => {
    const KNOWN_SLOTS = ['time-pre-market', 'time-after-hours', 'before-market', 'after-market'];
    const es = JSON.parse(readFileSync('lib/i18n/messages/es/research.json', 'utf8'));
    const resolve = (key: string): string | undefined =>
        key.replace(/^research\./, '').split('.').reduce((acc: unknown, part) => (acc as Record<string, unknown>)?.[part], es) as string | undefined;
    assert.match(memo, /Object\.hasOwn\(CATALYST_TIME_KEYS, catalyst\.time\)/, 'memo debe pasar catalyst.time por CATALYST_TIME_KEYS con hasOwn');
    for (const slot of KNOWN_SLOTS) {
        // La clave del slot vive en CATALYST_TIME_KEYS dentro del propio memo.
        assert.ok(memo.includes(`'${slot}': 'research.memo.`), `memo sin clave para ${slot}`);
        const keyMatch = new RegExp(`'${slot}': '(research\\.memo\\.[^']+)'`).exec(memo);
        assert.ok(keyMatch && resolve(keyMatch[1]), `clave de ${slot} sin texto en español`);
    }
    assert.doesNotMatch(memo, /` \$\{catalyst\.time\}`/, 'memo no debe renderizar catalyst.time en crudo');
});
