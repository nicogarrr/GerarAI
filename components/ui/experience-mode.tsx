'use client';

import { createContext, useContext, type ReactNode } from 'react';

import {
  DEFAULT_EXPERIENCE_MODE,
  type ExperienceMode,
} from '@/lib/ui/experience-mode';

/**
 * Modo de experiencia en cliente. Lo monta el layout autenticado con el
 * valor leído de la cookie en el servidor, así el primer render ya es el
 * del modo elegido (sin parpadeo ni salto de contenido). Fuera del
 * layout (páginas públicas, tests) el defecto es «avanzado», el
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
 * Explicación en lenguaje llano: solo se pinta en modo principiante.
 * En avanzado no ocupa sitio ni se repite en cada visita.
 */
export function BeginnerNote({
  children,
  className = 'text-sm leading-6 text-gray-400',
}: {
  children: ReactNode;
  className?: string;
}) {
  const mode = useExperienceMode();
  if (mode !== 'principiante') return null;
  return <p className={className}>{children}</p>;
}
