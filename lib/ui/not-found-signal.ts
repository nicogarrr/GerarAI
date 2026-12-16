'use client';

import { useSyncExternalStore } from 'react';

/**
 * Señal reactiva «estoy en una 404» compartida por NotFoundMarker (la
 * escribe) y el banner de instalación PWA (la lee). usePathname informa de
 * la ruta desconocida, que no está en la lista de suprimidas del banner, y
 * leer un atributo del documento en render no es reactivo: con la oferta ya
 * visible al llegar a la 404 el banner se quedaba pintado (QA 2026-12-16).
 */

let marked = false;
const listeners = new Set<() => void>();

export function markNotFound(on: boolean): void {
    if (marked === on) return;
    marked = on;
    for (const listener of listeners) listener();
}

export function useIsNotFound(): boolean {
    return useSyncExternalStore(
        (onChange) => {
            listeners.add(onChange);
            return () => {
                listeners.delete(onChange);
            };
        },
        () => marked,
        () => false,
    );
}
