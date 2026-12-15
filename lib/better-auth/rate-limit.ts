import type { BetterAuthOptions } from 'better-auth';

type RateLimitEnv = Partial<Record<'NODE_ENV' | 'APP_ENV' | 'AUTH_RATE_LIMIT_ENABLED', string | undefined>>;

/**
 * Limites de Better Auth (login, reset, 2FA...).
 *
 * El almacen por defecto de Better Auth es un Map en memoria del proceso. En
 * Vercel cada instancia de la funcion tiene el suyo y se vacia en cada arranque
 * en frio o despliegue, asi que "3 intentos de login cada 10 s por IP" se
 * multiplicaba por el numero de instancias vivas. Con base de datos (la misma
 * MongoDB de las sesiones, coleccion `rateLimit`) el contador es comun a todas.
 * Sin base de datos (solo la instancia de build) se queda en memoria.
 */
export function buildAuthRateLimit(
    { hasDatabase, env }: { hasDatabase: boolean; env: RateLimitEnv },
): NonNullable<BetterAuthOptions['rateLimit']> {
    return {
        enabled: env.NODE_ENV === 'production'
            || env.APP_ENV === 'production'
            || env.AUTH_RATE_LIMIT_ENABLED === 'true',
        storage: hasDatabase ? 'database' : 'memory',
        window: 60,
        max: 100,
        // Sin regla propia para '/sign-in/email': la integrada de better-auth
        // (3 intentos / 10 s por IP) es mas estricta que cualquier cupo por
        // minuto, y una customRules aqui la REEMPLAZARIA debilitandola. El
        // freno por cuenta vive en lib/auth/sign-in-attempt-limit.ts.
        customRules: {
            // Alta: cada signup crea una cuenta pending y dispara el correo
            // de aprobación; sin regla propia heredaba el cupo general
            // (100/min por IP), suficiente para inundar la bandeja de
            // aprobación y la colección de pendientes. 5/min deja margen a
            // reintentos legítimos (un alta real es una sola vez).
            '/sign-up/email': { window: 60, max: 5 },
            '/request-password-reset': { window: 60, max: 3 },
            '/reset-password': { window: 60, max: 5 },
            '/change-password': { window: 10, max: 3 },
            '/verify-password': { window: 60, max: 10 },
            '/delete-user': { window: 60, max: 3 },
            // 2FA: el código TOTP tiene 10^6 combinaciones y vive 30 s;
            // sin regla propia heredaba el cupo general (100/min por IP),
            // suficiente para barrer códigos contra una cuenta con la
            // contraseña ya robada. 5/min por IP deja margen a un error
            // de tecleo y corta el barrido. Activar/desactivar 2FA y
            // regenerar códigos de respaldo exigen contraseña, pero se
            // acotan igual: son operaciones de seguridad, no de uso diario.
            '/two-factor/verify-totp': { window: 60, max: 5 },
            '/two-factor/verify-backup-code': { window: 60, max: 5 },
            '/two-factor/enable': { window: 60, max: 5 },
            '/two-factor/disable': { window: 60, max: 5 },
            '/two-factor/generate-backup-codes': { window: 60, max: 5 },
            // Acceso por username: misma dureza que el integrado de
            // /sign-in/email (3/10 s por IP); sin regla propia caía al
            // cupo general y era la vía blanda de credential stuffing.
            '/sign-in/username': { window: 10, max: 3 },
            // OAuth: arrancar el flujo y volver del proveedor también
            // tienen freno por IP (el alta OAuth nace aprobada, así que
            // este límite es la primera barrera anti-abuso junto a la
            // verificación de email del proveedor).
            '/sign-in/social': { window: 60, max: 10 },
            '/callback/google': { window: 60, max: 20 },
            '/callback/apple': { window: 60, max: 20 },
            '/callback/github': { window: 60, max: 20 },
        },
    };
}
