/**
 * Tour guiado de primera vez: una vez terminado (o saltado) no vuelve a
 * salir solo; se repite desde Ayuda (?tour=1). Persistido solo en ESTE
 * navegador Y POR USUARIO, igual que el alta de «Primeros pasos»
 * (onboarding-completion): sin servidor de por medio.
 */
import type { StorageLike } from '@/lib/research/visit-baseline';

export const tourDoneKey = (userId: string) => `cavaai:tour-done:${userId}`;

export function isTourDone(storage: StorageLike, userId: string): boolean {
    return storage.getItem(tourDoneKey(userId)) === '1';
}

export function markTourDone(storage: StorageLike, userId: string): void {
    storage.setItem(tourDoneKey(userId), '1');
}
