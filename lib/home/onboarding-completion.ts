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
