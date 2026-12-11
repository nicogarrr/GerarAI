/**
 * Guarda de honestidad de entregas de alertas (resto de F73): una alerta
 * cuyo canal no tiene registro de entrega no puede mostrarse como
 * «pendiente» — no hay envío en curso, la etiqueta inventaría uno.
 * Ejecución: node --experimental-strip-types --test scripts/alerts-delivery-honesty-guard.test.ts
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';

const here = dirname(fileURLToPath(import.meta.url));
const source = (rel: string) => readFileSync(join(here, '..', rel), 'utf8');

void test('sin registro de entrega la etiqueta honesta es «sin registro», nunca «pendiente»', () => {
    const manager = source('components/alerts/AlertsManager.tsx');
    assert.ok(!manager.includes("?? 'pendiente'"), 'el fallback no puede inventar un envío pendiente');
    assert.match(manager, /status == null\s*\? ti\('alerts.deliveryLabels.status.none'\)\s*: etiquetaEstadoEntrega\(status, ti\)/,
        'ausencia de entrega traducida directamente, sin recodificar texto visible');
});
