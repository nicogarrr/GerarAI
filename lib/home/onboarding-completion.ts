/**
 * «Primeros pasos» del inicio: al completar los cuatro pasos la tarjeta se
 * retira sola y no vuelve — el alta ya está hecha y la escalera deja de
 * aportar. Persistido solo en ESTE navegador, como la referencia de última
 * visita (visit-baseline): sin servidor de por medio.
 */
import type { StorageLike } from '@/lib/research/visit-baseline';

export const ONBOARDING_COMPLETE_KEY = 'cavaai:onboarding-complete';

export function isOnboardingComplete(storage: StorageLike): boolean {
    return storage.getItem(ONBOARDING_COMPLETE_KEY) === '1';
}

export function markOnboardingComplete(storage: StorageLike): void {
    storage.setItem(ONBOARDING_COMPLETE_KEY, '1');
}
