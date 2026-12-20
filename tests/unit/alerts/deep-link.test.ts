import { describe, expect, it } from 'vitest';
import {
    alertEventHref,
    alertRuleHref,
    filterInboxActionableEvents,
    isInboxActionableEvent,
} from '@/lib/alerts/deep-link';
import { parseAlertListUrlState } from '@/lib/alerts/list-url-state';

// Regresión re-test 2026-12-20: Inicio enseñaba un aviso/regla que al
// pulsarlo no existía en Accionables. El criterio de Inicio es el de
// la bandeja «por revisar» del servidor y cada enlace aterriza en la
// fila exacta (búsqueda + filtro + fila/grupo abiertos).
describe('coherencia Inicio ↔ Alertas', () => {
    it('solo es accionable lo abierto crítica/alta, como priority_only del servidor', () => {
        expect(isInboxActionableEvent({ status: 'open', severity: 'critical' })).toBe(true);
        expect(isInboxActionableEvent({ status: 'open', severity: 'high' })).toBe(true);
        expect(isInboxActionableEvent({ status: 'open', severity: 'medium' })).toBe(false);
        expect(isInboxActionableEvent({ status: 'acknowledged', severity: 'critical' })).toBe(false);
        expect(isInboxActionableEvent({ status: 'resolved', severity: 'high' })).toBe(false);
        expect(isInboxActionableEvent({ status: 'snoozed', severity: 'high' })).toBe(false);
        expect(isInboxActionableEvent({ status: null, severity: null })).toBe(false);
    });

    it('la muestra de reserva se filtra al mismo conjunto que Accionables', () => {
        const sample = [
            { id: 1, status: 'open', severity: 'medium' },
            { id: 2, status: 'open', severity: 'high' },
            { id: 3, status: 'resolved', severity: 'critical' },
        ];
        expect(filterInboxActionableEvents(sample).map((item) => item.id)).toEqual([2]);
    });

    it('la regla enlaza a su fila exacta visible (todas, abierta, grupo desplegado)', () => {
        const href = alertRuleHref({ _id: '42', symbol: 'vsat' });
        expect(href.startsWith('/alerts?')).toBe(true);
        expect(href.endsWith('#reglas')).toBe(true);
        const state = parseAlertListUrlState(href.slice(href.indexOf('?'), href.indexOf('#')));
        expect(state.query).toBe('VSAT');
        // «all», no el defecto «accionables» que esconde automáticas
        // no disparadas en la última evaluación.
        expect(state.filter).toBe('all');
        expect([...state.openRows]).toEqual(['42']);
        expect([...state.openGroups]).toEqual(['group:VSAT']);
    });

    it('el grupo de una regla con sufijo de bolsa es el que pinta la lista', () => {
        const href = alertRuleHref({ _id: '7', symbol: 'SAN.MC' });
        const state = parseAlertListUrlState(href.slice(href.indexOf('?'), href.indexOf('#')));
        expect(state.query).toBe('SAN.MC');
        expect([...state.openGroups]).toEqual(['group:SAN']);
    });

    it('el evento enlaza a la bandeja filtrada por su ticker y desplegada', () => {
        expect(alertEventHref({ ticker: 'vsat' })).toBe('/alerts?q=VSAT&expanded=1#disparadas');
        expect(alertEventHref({ ticker: null })).toBe('/alerts?expanded=1#disparadas');
    });
});
