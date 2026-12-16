import { AppError } from '@/lib/types/errors';

/**
 * Detecta errores de "motor de análisis no disponible" (el backend FastAPI
 * está apagado o es inalcanzable desde Vercel).
 *
 * - ExternalAPIError: el fetch al backend ni siquiera respondió
 *   (ECONNREFUSED, DNS, timeout…).
 * - RESEARCH_API_ERROR con 5xx: el backend respondió pero está fallando
 *   (arrancando, dependencia caída…).
 * - RESEARCH_API_ERROR 429: el limitador del backend pide esperar
 *   (saturación transitoria, p. ej. reintentar /research en frío mientras
 *   los lotes de la clasificación anterior aún ocupan el backend). Es
 *   indisponibilidad temporal con reintento accionable, no un error del
 *   usuario: sin esto subía al error boundary («Error inesperado» con
 *   referencia) y reintentar desde ahí repetía el mismo choque.
 *
 * El resto de 4xx (auth, validación, no encontrado) NO cuentan como
 * backend caído: deben seguir propagándose para no ocultar errores reales.
 */
export function isBackendUnavailableError(error: unknown): boolean {
  if (!(error instanceof AppError)) return false;
  if (error.code === 'EXTERNAL_API_ERROR') return true;
  return error.code === 'RESEARCH_API_ERROR' && (error.statusCode >= 500 || error.statusCode === 429);
}
