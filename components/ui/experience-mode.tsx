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
/**
 * Detalle técnico por sección (P2.7): en principiante va plegado tras
 * un resumen a un toque (no se borra ni se esconde del DOM: sigue
 * accesible y buscable); en avanzado se pinta abierto, como siempre.
 * Independiente del horizonte de inversión: solo manda el modo.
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
  // Experto (avanzado): detalle abierto. Principiante e intermedio:
  // plegado tras un toque grande, sin salir de la misma pantalla.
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

/**
 * Resumen en lenguaje llano: principiante e intermedio lo ven sin tocar
 * nada; experto no repite lo que ya sabe. Misma pantalla, densidad
 * progresiva: ningún dato se oculta, solo cambia el contexto visible.
 */
export function PlainSummary({
  children,
  className = 'text-base leading-7 text-gray-300',
}: {
  children: ReactNode;
  className?: string;
}) {
  const mode = useExperienceMode();
  if (mode === 'avanzado') return null;
  return <p className={className}>{children}</p>;
}

/**
 * Siguiente paso concreto («pulsa Indexar ahora»): visible para
 * principiante e intermedio junto a la acción, no enterrado en el
 * detalle técnico plegado.
 */
export function NextStep({
  children,
  className = 'text-base leading-7 text-gray-300',
}: {
  children: ReactNode;
  className?: string;
}) {
  const mode = useExperienceMode();
  if (mode === 'avanzado') return null;
  return <p className={className}>{children}</p>;
}
