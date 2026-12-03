/**
 * F173+F177: un control que ejecuta un proceso debe decirlo en su
 * etiqueta. Nada de CTAs con pinta informativa («Revisar») que lanzan
 * revisiones ni checkboxes con pinta de preferencia persistente que
 * disparan evaluaciones de una sola vez.
 */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const alerts = readFileSync('components/alerts/AlertsManager.tsx', 'utf8');
const insider = readFileSync('components/insider/InsiderSignalsView.tsx', 'utf8');

test('las alertas no exponen un CTA de revisión que no evalúa la alerta', () => {
    // «Ejecutar revisión» lanzaba la revisión de expectativas del módulo de
    // fundamentales, no evaluaba la regla: ni el gestor ni la lista lo ofrecen.
    const list = readFileSync('components/alerts/AlertsList.tsx', 'utf8');
    const esAlerts = JSON.parse(readFileSync('lib/i18n/messages/es/alerts.json', 'utf8'));
    for (const source of [alerts, list]) {
        assert.doesNotMatch(source, /alerts\.list\.review/);
        assert.doesNotMatch(source, />\s*Revisar\s*</);
    }
    assert.equal(esAlerts.list.review, undefined);
    assert.equal(esAlerts.list.reviewAria, undefined);
});

test('la pantalla insider no expone el botón de depuración del aviso Telegram', () => {
    assert.doesNotMatch(insider, /Evaluar aviso Telegram ahora/);
    assert.doesNotMatch(insider, /Avisarme por Telegram/);
    assert.doesNotMatch(insider, /type="checkbox"[^>]*notify/);
});
