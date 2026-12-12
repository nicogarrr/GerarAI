import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

/**
 * Unión #8095 + #8098 (F-7 de A15): un fallo a mitad del lote de alertas
 * no aborta el resto ni miente. El progreso n de m lo anuncia la barra
 * (bulkProgress), el resultado separa hechas de fallidas con conteos
 * (aviso si algo se hizo, error si falló todo, con la causa del primer
 * fallo) y Reintentar repite solo las fallidas. La lógica pura se prueba
 * en tests/unit/alerts/bulk-run.test.ts; este guard fija el cableado.
 */
const manager = readFileSync('components/alerts/AlertsManager.tsx', 'utf8');

void test('el lote anuncia progreso y reintenta solo las fallidas', () => {
    assert.match(manager, /onProgress: \(done, total\) => setBulkProgress\(\{ done, total \}\)/);
    assert.match(manager, /bulkSnoozeRef\.current\(result\.failed\)/);
    assert.match(manager, /bulkDeleteRef\.current\(result\.failed\)/);
    assert.doesNotMatch(manager, /bulk(?:Snooze|Delete)Ref\.current\(targets\)/);
    // Recarga siempre tras el lote: las ya hechas no quedan visibles.
    assert.equal((manager.match(/await loadAlerts\(true\);/g)?.length ?? 0) >= 2, true);
});

void test('parcial con conteos: aviso si algo se hizo, error si falló todo, con causa', () => {
    assert.equal(manager.match(/result\.done\.length > 0 \? toast\.warning : toast\.error/g)?.length, 2);
    assert.equal(manager.match(/description: getFriendlyErrorMessage\(result\.firstError/g)?.length, 2);
    assert.match(manager, /alerts\.toast\.bulkPartialSnoozed/);
    assert.match(manager, /alerts\.toast\.bulkPartialDeleted/);
    for (const lang of ['es', 'en']) {
        const messages = JSON.parse(readFileSync(`lib/i18n/messages/${lang}/alerts.json`, 'utf8'));
        assert.match(messages.toast.bulkPartialSnoozed, /\{done\}.*\{total\}.*\{date\}.*\{failed\}/);
        assert.match(messages.toast.bulkPartialDeleted, /\{done\}.*\{total\}.*\{failed\}/);
        assert.match(messages.view.bulkProgress, /\{done\}.*\{total\}/);
    }
});
