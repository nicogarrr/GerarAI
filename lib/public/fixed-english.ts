/**
 * Rutas públicas de idioma fijo inglés (`/en` y `/demo`): su cuerpo es
 * inglés cuando se sirve la ruta (la preferencia ES para /demo redirige
 * a /ejemplo en middleware), así que `<html lang>`, la cabecera y el pie deben
 * concordar con o sin cookie (PAS-13/UI-08). Navegar a/desde ellas exige
 * recargar el documento (ver LocaleBoundaryLink): los layouts raíz y
 * público no se remontan con la navegación cliente.
 */
export const FIXED_ENGLISH_PATHS: ReadonlySet<string> = new Set(['/en', '/demo']);

export function isFixedEnglishPath(path: string | null | undefined): boolean {
    if (!path) return false;
    return FIXED_ENGLISH_PATHS.has(path.split('?')[0]);
}
