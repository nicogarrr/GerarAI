/**
 * «Primeros pasos» del inicio: al completar los cuatro pasos la tarjeta se
 * retira sola y no vuelve — el alta ya está hecha y la escalera deja de
 * aportar. Persistido solo en ESTE navegador Y POR USUARIO (la clave lleva
 * el userId: dos cuentas en el mismo navegador no se pisan el alta), como la
 * referencia de última visita (visit-baseline): sin servidor de por medio.
 */
import type { StorageLike } from '@/lib/research/visit-baseline';

export const onboardingCompleteKey = (userId: string) => `cavaai:onboarding-complete:${userId}`;

export function isOnboardingComplete(storage: StorageLike, userId: string): boolean {
    return storage.getItem(onboardingCompleteKey(userId)) === '1';
}

export function markOnboardingComplete(storage: StorageLike, userId: string): void {
    storage.setItem(onboardingCompleteKey(userId), '1');
}

/**
 * Alta ya hecha según la cuenta, sin depender de este navegador. El paso
 * del brief solo se comprobaba con las fichas abiertas aquí: un usuario
 * dado de alta que entraba desde otro navegador veía «Primeros pasos»
 * atascado (falso onboarding). Tampoco hace falta completar la escalera
 * entera: quien ya tiene posición o alerta Y otra señal de uso real
 * (watchlist de 2 o una tesis guardada) no está en su alta, está usando
 * la app; exigirle además el paso que le falta convertía la tarjeta en
 * un recordatorio permanente. La evidencia positiva basta: una lectura
 * fallida (null) en otra área no resucita la tarjeta si las demás ya
 * prueban el uso. Sin posición/alerta no hay alta hecha, aunque haya
 * watchlist y tesis: ese es justo el paso que la escalera propone.
 */
export function serverOnboardingComplete(input: {
    watchlistCount: number | null;
    holdingCount: number | null;
    alertCount: number | null;
    thesisCount: number | null;
}): boolean {
    const { watchlistCount, holdingCount, alertCount, thesisCount } = input;
    const positionOrAlert = (holdingCount ?? 0) > 0 || (alertCount ?? 0) > 0;
    const otherSignal = (watchlistCount ?? 0) >= 2 || (thesisCount ?? 0) > 0;
    return positionOrAlert && otherSignal;
}

/** Vuelta atrás desde Ayuda: «/inicio?primeros-pasos=1» vuelve a mostrar la
 *  tarjeta aunque se hubiera ocultado o completado (mismo patrón que el
 *  tour, ?tour=1). Ayuda es pública y no conoce al usuario: quien consume
 *  el parámetro es Inicio, que sí sabe quién es. */
export const ONBOARDING_RESHOW_PARAM = 'primeros-pasos';

export function clearOnboardingComplete(
    storage: StorageLike & { removeItem(key: string): void },
    userId: string,
): void {
    storage.removeItem(onboardingCompleteKey(userId));
}
