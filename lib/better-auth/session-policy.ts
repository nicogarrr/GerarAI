import type { BetterAuthOptions } from 'better-auth';

/**
 * Política de sesión explícita (1.000 MAU).
 *
 * Hasta ahora la sesión vivía de los valores por defecto de Better Auth:
 * un cambio de defecto en una actualización de la librería habría alargado
 * o acortado las sesiones en silencio. Se fijan aquí, con el mismo valor
 * efectivo que hoy (sin cambio de comportamiento para quien ya está dentro):
 *
 * - `expiresIn` 7 días: caducidad absoluta de la cookie de sesión.
 * - `updateAge` 24 h: la sesión se renueva como mucho una vez al día
 *   (escritura en Mongo acotada con 1.000 usuarios activos).
 * - `freshAge` 24 h: ventana en la que la sesión se considera «fresca»
 *   para operaciones sensibles de Better Auth.
 * - `cookieCache` apagado: cada petición valida la sesión contra Mongo.
 *   Con caché de cookie, revocar una sesión (p. ej. desde «Sesiones y
 *   dispositivos») tardaría hasta el maxAge en surtir efecto en ese
 *   navegador; para una app con datos de cartera manda la revocación
 *   inmediata sobre el ahorro de una lectura indexada.
 *
 * Módulo puro: lo prueban los guards sin levantar la app.
 */
export const SESSION_EXPIRES_IN_SECONDS = 60 * 60 * 24 * 7;
export const SESSION_UPDATE_AGE_SECONDS = 60 * 60 * 24;
export const SESSION_FRESH_AGE_SECONDS = 60 * 60 * 24;

export function buildSessionPolicy(): NonNullable<BetterAuthOptions['session']> {
    return {
        expiresIn: SESSION_EXPIRES_IN_SECONDS,
        updateAge: SESSION_UPDATE_AGE_SECONDS,
        freshAge: SESSION_FRESH_AGE_SECONDS,
        cookieCache: { enabled: false },
    };
}
