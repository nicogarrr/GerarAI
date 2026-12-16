/**
 * Recarga completa del documento. En la frontera de idioma fijo (/en,
 * /demo ↔ resto) la navegación de cliente no remonta los layouts raíz y
 * público, así que `<html lang>` y la cabecera conservarían el idioma de
 * origen (mismo motivo que LocaleBoundaryLink). Aislada para espiarla en
 * tests: `window.location.assign` no se puede redefinir en jsdom.
 */
export function hardNavigate(href: string): void {
    window.location.assign(href);
}
