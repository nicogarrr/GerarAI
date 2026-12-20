// Guard: coherencia Inicio ↔ Alertas (re-test 2026-12-20). Inicio
// enseñaba un aviso que no existía en Accionables y las reglas
// enlazaban a /alerts a secas, donde el filtro por defecto las
// escondía; la cola fechada/de reserva se mezclaba con reglas
// frescas sin declarar su foto; y «Calculando el total de la
// bandeja…» podía quedarse sin página ni error.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
// @ts-expect-error TS5097: extensión explícita para node --experimental-strip-types.
import { alertEventHref, alertRuleHref, filterInboxActionableEvents, isInboxActionableEvent } from '../lib/alerts/deep-link.ts';
// @ts-expect-error TS5097: extensión explícita para node --experimental-strip-types.
import { parseAlertListUrlState } from '../lib/alerts/list-url-state.ts';

const HOME_ROUTE = readFileSync('app/api/home/alerts/route.ts', 'utf8');
const OVERVIEW = readFileSync('components/PersonalizedOverview.tsx', 'utf8');
const MANAGER = readFileSync('components/alerts/AlertsManager.tsx', 'utf8');

test('criterio accionable único: abierto crítica/alta', () => {
    assert.equal(isInboxActionableEvent({ status: 'open', severity: 'high' }), true);
    assert.equal(isInboxActionableEvent({ status: 'open', severity: 'medium' }), false);
    assert.equal(isInboxActionableEvent({ status: 'resolved', severity: 'critical' }), false);
    assert.deepEqual(
        filterInboxActionableEvents([
            { id: 1, status: 'open', severity: 'low' },
            { id: 2, status: 'open', severity: 'critical' },
        ]).map((item) => item.id),
        [2],
    );
});

test('la muestra de reserva de Inicio se filtra y se declara degradada', () => {
    assert.ok(HOME_ROUTE.includes('filterInboxActionableEvents(triggered ?? [])'));
    assert.ok(HOME_ROUTE.includes('queueStale: true'));
    assert.ok(HOME_ROUTE.includes('queueAsOf: inbox.page.asOf'));
});

test('Inicio filtra también la caché y enlaza a la fila exacta', () => {
    assert.ok(OVERVIEW.includes('filterInboxActionableEvents(triggeredAlerts)'));
    assert.ok(OVERVIEW.includes('href={alertRuleHref(alert)}'));
    assert.ok(OVERVIEW.includes('alertEventHref(item)'));
    assert.ok(OVERVIEW.includes('alertQueueStale'));
});

test('el enlace de regla lo respeta el estado URL de la lista', () => {
    const href = alertRuleHref({ _id: '42', symbol: 'VSAT' });
    const state = parseAlertListUrlState(href.slice(href.indexOf('?'), href.indexOf('#')));
    assert.equal(state.query, 'VSAT');
    assert.equal(state.filter, 'all');
    assert.deepEqual([...state.openRows], ['42']);
    assert.deepEqual([...state.openGroups], ['group:VSAT']);
    assert.equal(alertEventHref({ ticker: 'VSAT' }), '/alerts?q=VSAT&expanded=1#disparadas');
});

test('«calculando total» degrada a error con reintento, no se queda colgado', () => {
    assert.ok(MANAGER.includes('ALERTS_READ_TIMEOUT_MS + 5_000'));
    assert.ok(MANAGER.includes('id="reglas"'));
});
