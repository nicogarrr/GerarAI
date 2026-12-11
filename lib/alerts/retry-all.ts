/**
 * Un solo «Reintentar todo» para /alerts (vivo 2026-12-11: la página tenía
 * cuatro botones de reintento distintos — «Mis alertas», «Reintentar
 * consulta», «Volver a consultar» ×2 — y pulsar uno solo no recuperaba el
 * resto).
 *
 * `AlertsManager` y `DeliveryChannelsPanel` no comparten estado: el gestor
 * carga las alertas y su propia lectura de canales, y el panel vuelve a
 * cargar Telegram/correo/push por su cuenta. El botón único vive en el
 * gestor y, además de recargar lo suyo, emite este evento; el panel lo
 * escucha y recarga sus tres canales. Un `CustomEvent` con nombre propio
 * (no un string suelto en cada componente) para que el emisor y el receptor
 * no puedan divergir.
 */
export const ALERTS_RETRY_ALL_EVENT = 'gerarai:alerts-retry-all';

export function dispatchAlertsRetryAll(): void {
    if (typeof window === 'undefined') return;
    window.dispatchEvent(new Event(ALERTS_RETRY_ALL_EVENT));
}

export function onAlertsRetryAll(handler: () => void): () => void {
    if (typeof window === 'undefined') return () => {};
    window.addEventListener(ALERTS_RETRY_ALL_EVENT, handler);
    return () => window.removeEventListener(ALERTS_RETRY_ALL_EVENT, handler);
}
