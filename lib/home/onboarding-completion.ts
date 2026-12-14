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
 * Pasos verificables en el servidor (watchlist, tesis y posición/alerta).
 * El cuarto paso, el brief, solo se comprobaba con las fichas abiertas en
 * ESTE navegador: un usuario ya dado de alta que entraba desde otro
 * navegador o dispositivo veía «Primeros pasos» atascado en 3 de 4 para
 * siempre (falso onboarding), aunque su cuenta ya tuviera watchlist, tesis
 * y cartera. Una tesis guardada prueba que ya pasó por la ficha, así que
 * con los pasos de servidor completos el alta está hecha sin depender del
 * almacenamiento local. null = lectura aún no resuelta o fallida: no se
 * afirma nada.
 */
export function serverOnboardingComplete(input: {
    watchlistCount: number | null;
    holdingCount: number | null;
    alertCount: number | null;
    thesisCount: number | null;
}): boolean {
    const { watchlistCount, holdingCount, alertCount, thesisCount } = input;
    if (watchlistCount === null || holdingCount === null || alertCount === null || thesisCount === null) {
        return false;
    }
    return watchlistCount >= 2 && thesisCount > 0 && (holdingCount > 0 || alertCount > 0);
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
