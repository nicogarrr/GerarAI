import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

// /metodologia es la página pública de transparencia: explica fuentes,
// motores y límites que afectan a confiar en una cifra. No es el parte de
// operaciones del dueño: fuera la sección de costes (proveedor LLM y su
// cadena de respaldo, servidor y proxy), la mecánica de proveedores
// (endpoints, claves, caché, «cuando está configurada»), el anexo que
// repetía capas y límites, y los botones al espacio de trabajo que solo
// pedían iniciar sesión (navegación duplicada con su aviso explicativo).
const page = readFileSync('app/(public)/metodologia/page.tsx', 'utf8');
const es = JSON.parse(readFileSync('lib/i18n/messages/es/landing.json', 'utf8'));
const en = JSON.parse(readFileSync('lib/i18n/messages/en/landing.json', 'utf8'));

test('sin costes ni operaciones internas en la metodología pública (ES y EN)', () => {
    for (const dict of [es, en]) {
        assert.equal(dict.metodologia.costs, undefined);
        assert.equal(dict.metodologia.publicNotice, undefined);
        assert.equal(dict.metodologia.actions, undefined);
        assert.equal(dict.metodologia.annex.provenance, undefined);
        assert.equal(dict.metodologia.annex.pit, undefined);
        for (const source of Object.values(dict.metodologia.sources) as Array<Record<string, string>>) {
            assert.equal(source.cta, undefined);
        }
    }
    const copy = JSON.stringify([es.metodologia, en.metodologia]);
    assert.doesNotMatch(copy, /OpenCode|DeepSeek|Gemini|Oracle|Caddy|autoalojad|self-hosted|suscripción del dueño|owner's subscription/);
    assert.doesNotMatch(copy, /Legacy Endpoint|profile2|chart API|caché de 60|60 s cache|cuando está configurada|when configured|factors-v0|PIT\/OOS|top-N/);
    assert.doesNotMatch(page, /id="costes"|#costes|publicNotice/);
});

test('una sola CTA: sin botones al espacio de trabajo desde la página pública', () => {
    for (const href of ['/research', '/mercados', '/insider', '/knowledge', '/search', '/propicks']) {
        assert.doesNotMatch(page, new RegExp(`href="${href}"`), href);
    }
    // La llamada final a crear cuenta / ir al panel se conserva.
    assert.match(page, /landing\.metodologia\.cta\.signUp/);
    assert.match(page, /href="\/help"/);
});
