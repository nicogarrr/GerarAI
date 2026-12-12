import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

/**
 * A16 flujos (F-7 de A15): un fallo a mitad del borrado/pausa en lote no
 * aborta el resto ni deja la lista mintiendo. El lote sigue con las demás,
 * recarga siempre, el toast parcial dice hechas/falladas y Reintentar
 * repite solo las fallidas.
 */
const source = readFileSync('components/alerts/AlertsManager.tsx', 'utf8');

test('el lote aisla el fallo por alerta y sigue con el resto', () => {
    const runBulk = source.match(/const runBulk = async \([\s\S]*?\n    \};/);
    assert.ok(runBulk, 'runBulk no encontrado');
    assert.match(runBulk[0], /failed\.push\(target\)/);
    assert.match(runBulk[0], /await loadAlerts\(true\)/);
    // Reintentar solo las fallidas, nunca el lote entero.
    assert.match(runBulk[0], /onRetry: \(\) => void retry\(failed\)/);
    assert.doesNotMatch(runBulk[0], /retry\(targets\)/);
});

test('borrado y pausa en lote anuncian el parcial con conteos', () => {
    assert.match(source, /alerts\.toast\.bulkDeletedPartial/);
    assert.match(source, /alerts\.toast\.bulkSnoozedPartial/);
    for (const lang of ['es', 'en']) {
        const messages = JSON.parse(readFileSync(`lib/i18n/messages/${lang}/alerts.json`, 'utf8'));
        assert.match(messages.toast.bulkDeletedPartial, /\{done\}.*\{total\}.*\{failed\}/);
        assert.match(messages.toast.bulkSnoozedPartial, /\{done\}.*\{total\}.*\{failed\}/);
    }
});
