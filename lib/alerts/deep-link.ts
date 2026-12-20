/**
 * Coherencia Inicio ↔ Alertas: un solo criterio de «accionable» y
 * enlaces que aterrizan en la fila exacta.
 *
 * La bandeja «por revisar» (Accionables) del servidor es
 * `priority_only=true`: eventos abiertos de severidad crítica/alta
 * (el mismo criterio que valida fetchAlertInboxPage en
 * lib/actions/alerts.actions). Inicio pintaba, cuando la proyección
 * exacta no llegaba a tiempo, la muestra de disparadas recientes sin
 * filtrar (cualquier estado/severidad): enseñaba un aviso que en
 * Accionables no existía y, al pulsarlo, la bandeja no lo contenía
 * (re-test 2026-12-20). Y las filas de regla de Inicio enlazaban a
 * /alerts a secas: el filtro por defecto de la lista de reglas
 * («accionables») esconde las automáticas no disparadas en la última
 * evaluación, así que la regla pulsada tampoco aparecía.
 *
 * Módulo puro (sin alias de servidor): lo usan la ruta de Inicio, el
 * componente de Inicio y el guard de `node --test`.
 */
// @ts-expect-error TS5097: Node strip-types requires an explicit relative extension.
import { groupSymbol } from './list-view.ts';

/** Evento que existe en la bandeja «por revisar» del servidor. */
export function isInboxActionableEvent(item: {
    status?: string | null;
    severity?: string | null;
}): boolean {
    return item.status === 'open'
        && (item.severity === 'critical' || item.severity === 'high');
}

/** La cola de Inicio solo puede contener eventos de Accionables. */
export function filterInboxActionableEvents<T extends {
    status?: string | null;
    severity?: string | null;
}>(items: readonly T[]): T[] {
    return items.filter((item) => isInboxActionableEvent(item));
}

/**
 * Enlace exacto a una regla: búsqueda por su símbolo (la comparten
 * bandeja y lista), filtro «todas» (el defecto «accionables» esconde
 * automáticas no disparadas), su grupo desplegado y su fila abierta.
 * Sin símbolo utilizable cae a la lista completa, nunca a una
 * búsqueda vacía que finja filtrar.
 */
export function alertRuleHref(rule: { _id: string; symbol?: string | null }): string {
    const symbol = (rule.symbol ?? '').trim().toUpperCase();
    const params = new URLSearchParams();
    if (symbol) params.set('q', symbol);
    params.set('filter', 'all');
    if (rule._id) params.set('open', rule._id);
    if (symbol) params.set('groups', `group:${groupSymbol(symbol)}`);
    return `/alerts?${params.toString()}#reglas`;
}

/**
 * Enlace exacto a un evento de la bandeja: la búsqueda por ticker la
 * aplica el servidor a toda la bandeja antes de paginar y
 * `expanded=1` despliega la página entera, así que el evento
 * accionable pulsado en Inicio está visible al aterrizar. Sin ticker
 * no hay búsqueda que lo aísle: la bandeja desplegada a secas.
 */
export function alertEventHref(item: { ticker?: string | null }): string {
    const ticker = (item.ticker ?? '').trim().toUpperCase();
    const params = new URLSearchParams();
    if (ticker) params.set('q', ticker);
    params.set('expanded', '1');
    return `/alerts?${params.toString()}#disparadas`;
}
