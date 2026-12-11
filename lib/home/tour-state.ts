/**
 * Tour guiado: ya no sale solo al entrar (auditoría 5); solo arranca
 * cuando se pide desde Ayuda (?tour=1). La marca registra que se terminó
 * o se saltó en ESTE navegador Y POR USUARIO, igual que el alta de
 * «Primeros pasos» (onboarding-completion): sin servidor de por medio.
 */
import type { StorageLike } from '@/lib/research/visit-baseline';

export const tourDoneKey = (userId: string) => `cavaai:tour-done:${userId}`;

export function isTourDone(storage: StorageLike, userId: string): boolean {
    return storage.getItem(tourDoneKey(userId)) === '1';
}

export function markTourDone(storage: StorageLike, userId: string): void {
    storage.setItem(tourDoneKey(userId), '1');
}
