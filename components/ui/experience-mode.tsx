'use client';

import { createContext, useContext, type ReactNode } from 'react';
import Link from 'next/link';

import { useT } from '@/lib/i18n/client';
import type { ExperienceMode } from '@/lib/ui/experience-mode';

/**
 * Nivel de detalle en cliente (Simple/Intermedio/Experto). Lo monta el
 * layout autenticado con el valor resuelto en el servidor (cuenta, o
 * cookie de este navegador), así el primer render ya es el del nivel
 * elegido (sin parpadeo ni salto de contenido). Fuera del layout
 * (páginas públicas, tests) el defecto es «avanzado» (Experto), el
 * comportamiento histórico de la app; dentro, el layout resuelve
 * cuenta > cookie > Simple y ese es el nivel que se ve y se marca.
 */
const ExperienceModeContext = createContext<ExperienceMode>('avanzado');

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
 * Explicación en lenguaje llano: solo se pinta en Simple. En Intermedio
 * y Experto no ocupa sitio ni se repite en cada visita; el dato que
 * acompaña es el mismo en los tres niveles.
 */
/**
 * Detalle técnico por sección (P2.7): en principiante e intermedio va
 * plegado tras un resumen a un toque grande (48 px, pensado también
 * para quien usa poco el móvil; no se borra ni se esconde del DOM:
 * sigue accesible y buscable); en avanzado (experto) se pinta abierto.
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
  className = 'text-base leading-7 text-gray-300',
}: {
  children: ReactNode;
  className?: string;
}) {
  const mode = useExperienceMode();
  if (mode !== 'principiante') return null;
  return <p className={className}>{children}</p>;
}

/**
 * Resumen llano progresivo, misma pantalla para los tres perfiles:
 * principiante e intermedio lo ven sin tocar nada; solo principiante
 * ve además el siguiente paso. En experto no ocupa sitio (el detalle
 * ya va abierto y la explicación básica no se repite).
 */
export function PlainSummary({
  children,
  nextStep,
  className = 'rounded-xl border border-gray-800 bg-surface-1 p-4 text-base leading-7 text-gray-300',
}: {
  children: ReactNode;
  nextStep?: ReactNode;
  className?: string;
}) {
  const mode = useExperienceMode();
  if (mode === 'avanzado') return null;
  return (
    <div className={className}>
      <p>{children}</p>
      {mode === 'principiante' && nextStep ? (
        <p className="mt-2 font-medium text-teal-200">{nextStep}</p>
      ) : null}
    </div>
  );
}

/**
 * Siguiente paso concreto («pulsa Indexar ahora»): visible para Simple
 * e Intermedio junto a la acción, no enterrado en el detalle técnico
 * plegado. En Experto no ocupa sitio.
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

/**
 * Acceso visible al nivel desde la propia pantalla (Inicio, ficha):
 * dice el nivel efectivo y lleva a Ajustes > Perfil, donde el selector
 * lo muestra marcado. Objetivo táctil de 44 px.
 */
export function ExperienceLevelLink({ className = '' }: { className?: string }) {
  const mode = useExperienceMode();
  const t = useT();
  return (
    <Link
      href="/settings/perfil#nivel"
      data-testid="experience-level-link"
      data-experience-mode={mode}
      aria-label={`${t('settings.experience.title')}: ${t(`settings.experience.options.${mode}`)}`}
      className={`inline-flex min-h-11 shrink-0 items-center gap-1.5 rounded-lg border border-gray-700/60 px-3 text-sm text-gray-300 transition-colors hover:border-teal-700/60 hover:text-teal-200 ${className}`}
    >
      <span className="text-gray-500">{t('settings.experience.title')}</span>
      <span className="font-semibold text-teal-200">{t(`settings.experience.options.${mode}`)}</span>
    </Link>
  );
}
