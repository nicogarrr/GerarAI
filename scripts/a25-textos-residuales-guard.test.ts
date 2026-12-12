/**
 * A25 (criterio Nicolás 2026-12-12 21:38): residuos de la pasada de textos
 * útiles. Ningún rótulo en mayúsculas crudas en la vista principal
 * (OFICIAL/INFERIDO como copy visible) y la nota de umbral de alertas una
 * sola vez, en el formulario donde se decide, no repetida bajo la lista.
 * La honestidad no se pierde: la fuente sigue enlazada por dato
 * (ShareCapitalPanel) y lo estimado sigue marcado «Estimado».
 */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const esResearch = readFileSync('lib/i18n/messages/es/research.json', 'utf8');
const enResearch = readFileSync('lib/i18n/messages/en/research.json', 'utf8');
const manager = readFileSync('components/alerts/AlertsManager.tsx', 'utf8');

test('sin OFICIAL/INFERIDO en mayúsculas como copy visible en research', () => {
    assert.doesNotMatch(esResearch, /: "[^"]*\b(OFICIAL|INFERIDO)\b/);
    assert.doesNotMatch(enResearch, /: "[^"]*\b(OFFICIAL|INFERRED)\b/);
    assert.match(esResearch, /"inferred": "Estimado"/);
});

test('la nota de umbral de alertas se pinta una sola vez (formulario)', () => {
    assert.equal((manager.match(/thresholdNote/g) ?? []).length, 1);
    assert.match(manager, /alerts\.form\.thresholdNote/);
});
