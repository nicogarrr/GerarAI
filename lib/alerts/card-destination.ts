/**
 * F300-extensión: destino principal de una tarjeta de alerta del inicio.
 * La tarjeta entera navega (enlace estirado) al destino más útil: la
 * investigación del ticker si lo hay; si no, el documento fuente. Sin
 * ninguno, la tarjeta no es navegable. El CTA secundario queda por encima
 * (z-10) y conserva su propio destino.
 */
// @ts-expect-error TS5097: Node strip-types requires an explicit relative extension.
import { researchHref } from '../research/research-href.ts';
// @ts-expect-error TS5097: Node strip-types requires an explicit relative extension.
import { safeHttpUrl } from '../safe-http-url.ts';

export type AlertCardDestination = { href: string; external: boolean };

/** Una alerta puede traer varias clases de acciones ("LEN, LEN.B"): la ficha usa solo la primera. */
export function alertPrimaryTicker(ticker: string): string {
    return ticker.split(/[,\s]+/).filter(Boolean)[0] ?? ticker;
}

/**
 * Destino de "Revisar tesis": la tarjeta decidible de «Qué ha cambiado»
 * (Seguir, en Datos y fuentes), no la vista de tesis a secas: el aviso
 * NVDA aterrizaba en la tesis sin botones de decision (navegador
 * 2026-12-12). Con id de alerta, el ancla salta a su suceso; sin el, a la
 * seccion. Nunca un ticker con coma o espacio (daba 404).
 */
export function alertThesisHref(ticker: string, alertId?: number | null): string {
    const base = researchHref(alertPrimaryTicker(ticker), '?view=fuentes');
    return alertId != null ? `${base}#thesis-alert-${alertId}` : `${base}#cambios`;
}

export function alertCardDestination(item: {
    id?: number | null;
    ticker?: string | null;
    sourceUrl?: string | null;
    alert_type?: string | null;
}): AlertCardDestination | null {
    // El resumen diario no tiene ticker ni documento fuente: su detalle
    // real es el digest de movimientos de la cartera, no /alerts.
    if (item.alert_type === 'daily_digest') {
        return { href: '/portfolio?tab=movimientos#portfolio-market-moves', external: false };
    }
    if (item.ticker) {
        // Mismo destino que el CTA visible: la tarjeta decidible del aviso.
        return { href: alertThesisHref(item.ticker, item.id), external: false };
    }
    // URL externa del backend: solo http(s) válida y normalizada una
    // vez (safeHttpUrl), nunca el valor crudo tal cual llegó.
    const sourceHref = safeHttpUrl(item.sourceUrl);
    if (sourceHref) {
        return { href: sourceHref, external: true };
    }
    return null;
}
