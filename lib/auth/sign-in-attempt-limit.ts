/**
 * Freno por CUENTA al credential stuffing (decisión de main/Nico): además del
 * límite por IP, el acceso (email o username) admite como mucho 10 intentos por identificador
 * normalizado en una ventana deslizante de 15 minutos. Ventana corta, sin
 * bloqueo permanente: un atacante puede molestar a la víctima 15 min, no
 * bloquearla para siempre.
 *
 * En memoria del proceso: el despliegue es una sola instancia; si algún día
 * hay varias, esto pasa a la tabla rateLimit de better-auth.
 */

const WINDOW_MS = 15 * 60 * 1000;
const MAX_ATTEMPTS = 10;
const MAX_KEYS = 10_000;

const attempts = new Map<string, number[]>();

export function resetSignInEmailAttempts(): void {
    attempts.clear();
}

/** Normaliza como el resto del pipeline de auth; no-string devuelve null. */
export function normalizeSignInEmail(email: unknown): string | null {
    if (typeof email !== 'string') return null;
    const normalized = email.trim().toLowerCase();
    return normalized || null;
}

/**
 * Registra un intento y devuelve true si DEBE rechazarse (429): ya hubo
 * MAX_ATTEMPTS en la ventana.
 *
 * Un intento RECHAZADO no se registra. Antes sí: con IPs rotando (el límite
 * por IP no frena a un atacante distribuido) el array de una víctima crecía
 * sin cota durante 15 min —memoria del proceso a merced del atacante— y cada
 * rechazo empujaba la ventana, así que seguir golpeando mantenía a la
 * víctima bloqueada indefinidamente. Sin registrar rechazos el cupo sigue
 * siendo el mismo (10 intentos admitidos por ventana) y el bloqueo caduca
 * solo aunque el ataque continúe.
 */
export function signInEmailLimited(email: string, now = Date.now()): boolean {
    // Limpieza acotada: sin ella un atacante con emails inventados infla el Map.
    if (attempts.size >= MAX_KEYS && !attempts.has(email)) {
        const cutoff = now - WINDOW_MS;
        for (const [key, stamps] of attempts) {
            const live = stamps.filter((t) => t > cutoff);
            if (live.length === 0) attempts.delete(key);
        }
        if (attempts.size >= MAX_KEYS) {
            // Peor caso: todo reciente; se cae la entrada más antigua.
            const oldest = attempts.keys().next().value;
            if (oldest !== undefined) attempts.delete(oldest);
        }
    }
    const stamps = (attempts.get(email) ?? []).filter((t) => t > now - WINDOW_MS);
    if (stamps.length >= MAX_ATTEMPTS) {
        // Rechazado: no se anota (ver cabecera). Se guarda la lista podada
        // para que la entrada no conserve marcas ya caducadas.
        attempts.set(email, stamps);
        return true;
    }
    stamps.push(now);
    attempts.set(email, stamps);
    return false;
}
