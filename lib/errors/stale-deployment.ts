import { reloadPage } from '@/lib/reload-page';

/**
 * Despliegue nuevo con pestaña vieja: el cliente pide una Server Action (o un
 * chunk) de la versión anterior y Next responde «Failed to find Server
 * Action … older or newer deployment». Sin esto el usuario aterriza en
 * «Algo ha fallado» (global-error) y Reintentar con reset() no sale de ahí,
 * porque el HTML/JS en memoria sigue siendo el de la versión anterior.
 * La única salida real es recargar el documento una vez.
 */
const STALE_DEPLOYMENT_RE =
  /failed to find server action|server action "[^"]+" was not found on the server|older or newer deployment|chunkloaderror|loading chunk [\w-]+ failed|failed to load chunk/i;

export function isStaleDeploymentError(error: unknown): boolean {
  const message =
    error instanceof Error ? error.message : typeof error === 'string' ? error : '';
  return STALE_DEPLOYMENT_RE.test(message);
}

const GUARD_KEY = 'gerarai:stale-deployment-reload';
const GUARD_WINDOW_MS = 60_000;

/**
 * Recarga una sola vez por ventana: si tras recargar el error persiste (no era
 * despliegue, es un fallo real), no entra en bucle y se enseña la vista de
 * error normal. Devuelve si disparó la recarga.
 */
export function reloadOnceForStaleDeployment(error: unknown): boolean {
  if (!isStaleDeploymentError(error) || typeof window === 'undefined') return false;
  try {
    const last = Number(window.sessionStorage.getItem(GUARD_KEY) ?? 0);
    if (Number.isFinite(last) && Date.now() - last < GUARD_WINDOW_MS) return false;
    window.sessionStorage.setItem(GUARD_KEY, String(Date.now()));
  } catch {
    // Sin sessionStorage (modo privado estricto) recargamos igual: es la
    // salida del error de despliegue y el boundary no se re-monta en bucle
    // porque el documento nuevo ya trae la versión vigente.
  }
  reloadPage();
  return true;
}
