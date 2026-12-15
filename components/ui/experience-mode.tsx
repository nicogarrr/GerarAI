'use client';

import { createContext, useContext, type ReactNode } from 'react';

import {
  DEFAULT_EXPERIENCE_MODE,
  type ExperienceMode,
} from '@/lib/ui/experience-mode';

/**
 * Nivel de detalle en cliente (Simple/Intermedio/Experto). Lo monta el
 * layout autenticado con el valor resuelto en el servidor (cuenta, o
 * cookie de este navegador), así el primer render ya es el del nivel
 * elegido (sin parpadeo ni salto de contenido). Fuera del layout
 * (páginas públicas, tests) el defecto es «avanzado» (Experto), el
 * comportamiento histórico de la app.
 */
const ExperienceModeContext = createContext<ExperienceMode>(DEFAULT_EXPERIENCE_MODE);

export function ExperienceModeProvider({
  mode,
  children,
}: {
  mode: ExperienceMode;
  children: ReactNode;
}) {
  return (
    <ExperienceModeContext.Provider value={mode}>{children}</ExperienceModeContext.Provider>
  );
}

export function useExperienceMode(): ExperienceMode {
  return useContext(ExperienceModeContext);
}

/**
 * Detalle técnico por sección (P2.7): en Simple e Intermedio va plegado
 * tras un resumen a un toque grande (48 px; no se borra ni se esconde
 * del DOM: sigue accesible y buscable, es el mismo dato); en Experto se
 * pinta abierto, como siempre. Independiente del horizonte de
 * inversión: solo manda el nivel de detalle.
 */
export function AdvancedDetail({
  title,
  children,
  className = 'rounded-xl border border-gray-800 bg-surface-1 px-4 py-1',
}: {
  title: string;
  children: ReactNode;
  className?: string;
}) {
  const mode = useExperienceMode();
  if (mode === 'avanzado') {
    return <div className={className}>{children}</div>;
  }
  return (
    <details className={className}>
      <summary className="flex min-h-12 cursor-pointer list-none items-center gap-2 break-words py-2 text-base font-medium text-gray-200 [&::-webkit-details-marker]:hidden">
        {title}
      </summary>
      <div className="space-y-2 pb-3">{children}</div>
    </details>
  );
}

/**
 * Explicación en lenguaje llano: solo se pinta en Simple. En Intermedio
 * y Experto no ocupa sitio ni se repite en cada visita; el dato que
 * acompaña es el mismo en los tres niveles.
 */
export function BeginnerNote({
  children,
  className = 'text-base leading-7 text-gray-300',
}: {
  children: ReactNode;
  className?: string;
}) {
  const mode = useExperienceMode();
  if (mode !== 'principiante') return null;
  return <p className={className}>{children}</p>;
}
