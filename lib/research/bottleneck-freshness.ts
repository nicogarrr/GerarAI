/**
 * Frescura de cuellos de botella: una hipótesis o una señal de hace meses no
 * es una lectura de hoy, aunque el tema siga «detectado» por el umbral de
 * fuentes. Puro y con la fecha inyectada para poder testearlo.
 */

/** Días tras los que una hipótesis guardada se declara antigua. */
export const STALE_HYPOTHESIS_DAYS = 30;
/** Días sin señal nueva tras los que un tema detectado se declara antiguo. */
export const STALE_SIGNAL_DAYS = 45;

const DAY_MS = 86_400_000;

/** Edad en días enteros de una fecha ISO frente a hoy; null si no parsea. */
export function ageDays(iso: string | null | undefined, today: Date): number | null {
    if (!iso) return null;
    const at = Date.parse(iso);
    if (!Number.isFinite(at)) return null;
    return Math.floor((today.getTime() - at) / DAY_MS);
}

/**
 * Hipótesis antigua: por su propia edad, no solo por distancia a la última
 * señal. Antes, si la señal también era vieja (o no había), una hipótesis
 * del 18 de octubre se pintaba en diciembre sin ningún aviso.
 */
export function staleHypothesisAgeDays(
    createdAt: string | null | undefined,
    today: Date,
): number | null {
    const age = ageDays(createdAt, today);
    return age !== null && age > STALE_HYPOTHESIS_DAYS ? age : null;
}

/** Tema detectado pero sin señal reciente: se etiqueta, no se cuenta como vigente. */
export function isStaleSignal(lastSeen: string | null | undefined, today: Date): boolean {
    const age = ageDays(lastSeen, today);
    return age === null || age > STALE_SIGNAL_DAYS;
}
