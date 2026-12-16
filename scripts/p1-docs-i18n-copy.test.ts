/**
 * P1 docs/i18n: GerarAI vale para todos los plazos (intradía, corto, medio
 * y largo), ningún código interno snake_case se pinta como texto y el
 * compacto inglés no queda truncado frente a los diccionarios es/en.
 * Ejecución: node --experimental-strip-types --test scripts/p1-docs-i18n-copy.test.ts
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, readdirSync } from 'node:fs';

const SNAKE = /\b[a-z]{2,}(?:_[a-z0-9]{2,})+\b/;
// Único snake_case legítimo en copy: el ejemplo de nombre de usuario.
const SNAKE_ALLOW = new Set([
    'auth.signUp.usernamePlaceholder',
    // Los códigos de error son contrato público de la API en /developers
    // (unauthorized, forbidden_scope, ...): se documentan literales.
    'settings.developers.endpointsText',
    // La política de cookies nombra las cookies reales (#9813): transparencia
    // deliberada, no fuga interna.
    'landing.cookies.table.twoFactorPurpose',
    // Mensaje de validación para el autor del pick (#9835): nombra la clave
    // exacta de facts que debe declarar, como un código de error accionable;
    // lo consume la tooling de validación (validatePicks), no una vista pública.
    'propicks.validation.coverageBelowMin',
]);

function leaves(node: unknown, prefix = '', out: [string, string][] = []): [string, string][] {
    if (typeof node === 'string') out.push([prefix, node]);
    else if (node && typeof node === 'object') {
        for (const [key, value] of Object.entries(node)) {
            leaves(value, prefix ? `${prefix}.${key}` : key, out);
        }
    }
    return out;
}

function dict(locale: string, area: string): Record<string, unknown> {
    return JSON.parse(readFileSync(`lib/i18n/messages/${locale}/${area}.json`, 'utf8'));
}

void test('ningún mensaje es/en pinta snake_case interno', () => {
    const offenders: string[] = [];
    for (const locale of ['es', 'en']) {
        for (const file of readdirSync(`lib/i18n/messages/${locale}`)) {
            if (!file.endsWith('.json')) continue;
            const area = file.slice(0, -5);
            for (const [key, value] of leaves(dict(locale, area))) {
                const full = `${area}.${key}`;
                if (SNAKE.test(value) && !SNAKE_ALLOW.has(full)) offenders.push(`${locale}:${full}=${value}`);
            }
        }
    }
    assert.deepEqual(offenders, []);
});

void test('el compacto inglés no está truncado: una posición por hoja es, valor en', () => {
    const compact = JSON.parse(readFileSync('lib/i18n/messages/en.compact.json', 'utf8'));
    for (const file of readdirSync('lib/i18n/messages/es')) {
        if (!file.endsWith('.json')) continue;
        const area = file.slice(0, -5);
        const esLeaves = leaves(dict('es', area));
        const enByKey = new Map(leaves(dict('en', area)));
        const expected = esLeaves.map(([key]) => enByKey.get(key) ?? null);
        assert.deepEqual(compact[area], expected, `en.compact.json:${area} desalineado (regenerar con scripts/i18n-compact-en.mjs)`);
    }
});

void test('README y docs posicionan todos los plazos, sin exclusividad de largo plazo', () => {
    const es = readFileSync('README.md', 'utf8') + readFileSync('docs/README.es.md', 'utf8');
    for (const horizon of ['intradía', 'corto', 'medio', 'largo']) assert.match(es, new RegExp(horizon));
    assert.doesNotMatch(es, /inversores particulares a largo plazo|memoria de inversor a largo plazo/);
    assert.match(es, /no finge tiempo real|sin fingir tiempo real/);
    const en = readFileSync('README.en.md', 'utf8');
    for (const horizon of ['intraday', 'short', 'medium', 'long term']) assert.match(en, new RegExp(horizon));
    assert.doesNotMatch(en, /long-term investor's memory/);
    assert.match(en, /never fakes real time/);
});

void test('ThesisWatchPanel etiqueta estados, relaciones, tipos y decisiones (es/en)', () => {
    const panel = readFileSync('components/research/ThesisWatchPanel.tsx', 'utf8');
    // Nada crudo: ni el badge de estado ni la línea de evento ni la decisión.
    assert.doesNotMatch(panel, /\{item\.state\}/);
    assert.doesNotMatch(panel, /\{event\.relation\}/);
    assert.doesNotMatch(panel, /state_before\} → \{event\.state_after/);
    assert.doesNotMatch(panel, /decided', \{ decision \}\)/);
    for (const locale of ['es', 'en']) {
        const watch = (dict(locale, 'research') as { thesisWatch: Record<string, Record<string, string>> }).thesisWatch;
        assert.deepEqual(Object.keys(watch.states).sort(),
            ['confirmado', 'contradicho', 'cumplido', 'en_plazo', 'retrasado', 'sin_datos']);
        assert.deepEqual(Object.keys(watch.relations).sort(),
            ['actualiza', 'confirma', 'contradice', 'retrasa']);
        assert.deepEqual(Object.keys(watch.decisions).sort(),
            ['actualizar', 'descartar', 'mantener']);
        for (const group of ['states', 'relations', 'kinds', 'decisions']) {
            for (const value of Object.values(watch[group])) {
                assert.doesNotMatch(value, SNAKE);
            }
        }
    }
});
