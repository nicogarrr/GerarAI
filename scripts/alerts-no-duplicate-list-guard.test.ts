/**
 * Auditoría visual 2026-12-12 (equipo 3): /alerts pintaba la lista de
 * reglas DOS veces (carga/vacío/error/lista, luego «Disparadas» y otra vez
 * la misma lista), así que con cientos de reglas el ruido se duplicaba y
 * las disparadas quedaban enterradas entre las dos copias, justo lo que el
 * comentario «Disparadas ANTES de la lista» quería evitar. Además la
 * primera copia del error no tenía botón de reintento.
 */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const manager = readFileSync('components/alerts/AlertsManager.tsx', 'utf8');

test('la lista de reglas se pinta una sola vez', () => {
    assert.equal((manager.match(/<AlertsList\b/g) ?? []).length, 1);
    assert.equal((manager.match(/common\.states\.loadingAlerts/g) ?? []).length, 2, 'carga de la lista + fallback de Suspense');
});

test('las disparadas van antes que la lista de reglas', () => {
    const triggered = manager.indexOf("id=\"disparadas\"");
    const list = manager.indexOf('<AlertsList');
    assert.ok(triggered > -1 && list > -1 && triggered < list);
});

test('el error de carga conserva su reintento', () => {
    assert.match(manager, /<SectionLoadError[\s\S]{0,300}onRetry=\{\(\) => void loadAlerts\(\)\}/);
});
