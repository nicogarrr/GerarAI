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

void test('sin registro de entrega no se inventa «pendiente» ni se pinta chip por fila', () => {
    const manager = source('components/alerts/AlertsManager.tsx');
    assert.ok(!manager.includes("?? 'pendiente'"), 'el fallback no puede inventar un envío pendiente');
    // r61: por tarjeta solo se pinta la entrega fallida; la ausencia de
    // registro no se disfraza de pendiente ni repite «sin registro» en
    // cada fila (el estado de canales va una vez arriba).
    assert.match(manager, /item\.deliveries\[channel\]\?\.status === 'failed'/,
        'solo el fallo de entrega se pinta por tarjeta');
    assert.ok(!manager.includes('alerts.deliveryLabels.status.none'),
        'sin chip «sin registro» repetido por alerta');
});
