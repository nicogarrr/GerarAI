/**
 * Guard: la dirección de una alerta de precio no puede contradecir su etiqueta.
 *
 * El diálogo de alta ofrecía «Tipo de alerta» (price_above/price_below/...) y un
 * select de «Operador» independiente con valor inicial '>'. Elegir «Precio por
 * debajo de» sin tocar el operador guardaba rule_type=price_below con
 * condition.operator='>': el motor evalúa el OPERADOR, así que la alerta saltaba
 * cuando el precio SUBÍA, mientras la lista la anunciaba como «precio por debajo
 * de X». Reproducido en fixture: `MSFT: price_below > 9.0` con
 * condition {"operator": ">", "value": 9.0}.
 *
 * Fix: el select de tipo sincroniza la dirección ('>' para price_above, '<' para
 * price_below), el select de operador solo se muestra para price_change (donde la
 * dirección es una elección real) y queda limitado a las dos direcciones que la
 * etiqueta sabe pintar, y el alta deriva el operador del tipo como red de
 * seguridad ante estados viejos.
 *
 * Ejecución: node --experimental-strip-types --test scripts/alerts-direction-guard.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const alerts = readFileSync('components/alerts/AlertsManager.tsx', 'utf8');

describe('alta de alerta: dirección coherente con el tipo', () => {
    it('el select de tipo sincroniza el operador con la dirección del tipo', () => {
        const typeSelect = alerts.indexOf('onValueChange={(type: AlertType) =>');
        assert.ok(typeSelect !== -1);
        const block = alerts.slice(typeSelect, typeSelect + 2000);
        assert.match(block, /type === 'price_above'\s*\?\s*'>'/);
        assert.match(block, /type === 'price_below'\s*\?\s*'<'/);
    });

    it('el alta y la edición derivan el operador del tipo (red de seguridad)', () => {
        const helper = alerts.indexOf('const buildAlertInput');
        assert.ok(helper !== -1);
        const block = alerts.slice(helper, helper + 2500);
        assert.match(block, /operator:/);
        assert.match(block, /data\.type === 'price_above'\s*\?\s*'>'/);
        assert.match(block, /data\.type === 'price_below'\s*\?\s*'<'/);
        // Alta y edición pasan por el mismo helper: ninguna guarda al revés.
        assert.match(alerts, /buildAlertInput\(formData\)/);
        assert.match(alerts, /buildAlertInput\(editData\)/);
    });

    it('el select de operador solo se muestra para price_change', () => {
        assert.match(alerts, /\{value\.type === 'price_change' && \(\s*<div>\s*<Label htmlFor=\{ids\.operator\}/);
    });

    it('el operador de price_change solo admite las direcciones que la etiqueta pinta', () => {
        const labelAt = alerts.indexOf('htmlFor={ids.operator}');
        assert.ok(labelAt !== -1);
        const operatorBlock = alerts.slice(labelAt, labelAt + 1500);
        assert.match(operatorBlock, /<SelectItem value=">">/);
        assert.match(operatorBlock, /<SelectItem value="<">/);
        assert.doesNotMatch(operatorBlock, /<SelectItem value="(>=|<=|==)">/);
        assert.match(alerts, /value\.condition\.operator === '<' \? '<' : '>'/);
    });
});
