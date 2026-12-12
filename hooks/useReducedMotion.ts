"use client";

import { useSyncExternalStore } from 'react';

const QUERY = '(prefers-reduced-motion: reduce)';

/**
 * ¿El sistema pide movimiento reducido? Para animaciones que no pasan por
 * CSS (Recharts pinta con JS/SMIL y el bloque de globals.css no las para).
 * SSR y primera pintada asumen `false`; tras hidratar, el valor real manda
 * y reacciona si el usuario cambia el ajuste del sistema en caliente.
 * WCAG 2.2 SC 2.3.3.
 */
export function useReducedMotion(): boolean {
  return useSyncExternalStore(
    (onStoreChange) => {
      if (typeof window.matchMedia !== 'function') return () => {};
      const media = window.matchMedia(QUERY);
      media.addEventListener('change', onStoreChange);
      return () => media.removeEventListener('change', onStoreChange);
    },
    () => typeof window.matchMedia === 'function' && window.matchMedia(QUERY).matches,
    () => false,
  );
}
