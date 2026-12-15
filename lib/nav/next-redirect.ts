/**
 * Detecta los errores de redirect internos de Next.js (digest NEXT_REDIRECT).
 * Los catch de cliente deben re-lanzarlos (`if (isNextRedirectError(e)) throw e`)
 * en vez de tragarlos con un toast: forman parte de la navegación.
 */
export function isNextRedirectError(error: unknown): boolean {
  if (!error || typeof error !== 'object') return false;
  const digest = (error as { digest?: unknown }).digest;
  return typeof digest === 'string' && digest.includes('NEXT_REDIRECT');
}
